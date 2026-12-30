"""실험 4. 배치가 중단된 뒤 다시 실행했을 때의 누락·중복과 중복 요청 차단."""
import threading
from .common import *

TOTAL, CHUNK, AMT, ROUNDS = 2_000, 100, 1_000, 5
KILL_CHUNK = 11   # 11번째 묶음(1,001~1,100번)을 처리하던 중 연결을 끊는다


def prepare(admin, unique=True):
    reset(admin)
    has = bool(q(admin, "SHOW INDEX FROM transfers WHERE Key_name='uk_request_key'"))
    if unique and not has:
        ex(admin, "ALTER TABLE transfers ADD UNIQUE KEY uk_request_key (request_key)")
    if not unique and has:
        ex(admin, "ALTER TABLE transfers DROP INDEX uk_request_key")
    ex(admin, "INSERT INTO batch_jobs VALUES (1, %s, 0, 'RUNNING', NOW(6))", (TOTAL,))


def make_items(admin):
    ex(admin, "DELETE FROM batch_items")
    with admin.cursor() as c:
        c.executemany("INSERT INTO batch_items VALUES (%s,%s,%s,%s,%s)",
                      [(i, f"BATCH-1-{i:05d}", 1000 + i, 5000 + i, AMT) for i in range(1, TOTAL + 1)])


def apply_item(conn, it):
    """이체 1건을 반영한다. 이미 처리한 요청이면 잔액도 내역도 건드리지 않는다."""
    s, r, amt = it["sender_account_id"], it["receiver_account_id"], it["amount"]
    q(conn, "SELECT account_id FROM accounts WHERE account_id IN (%s,%s) ORDER BY account_id FOR UPDATE", (s, r))
    try:
        record(conn, s, r, amt, it["request_key"])
    except pymysql.err.IntegrityError as e:
        if e.args[0] == 1062:
            return False
        raise
    assert ex(conn, "UPDATE accounts SET balance = balance - %s WHERE account_id=%s AND balance >= %s", (amt, s, amt)) == 1
    ex(conn, "UPDATE accounts SET balance = balance + %s WHERE account_id=%s", (amt, r))
    return True


def checkpoint(conn, last):
    ex(conn, "UPDATE batch_jobs SET last_item_id=%s, status=IF(%s>=total_items,'DONE','RUNNING'), updated_at=NOW(6) WHERE job_id=1", (last, last))


def run_batch(strategy, kill=None, start=None):
    """kill(conn, chunk_no, item_no, where)이 참이면 그 지점에서 연결이 끊긴다."""
    conn = connect(); st = {"start_after": None, "skipped": 0, "applied": 0}
    last = one(conn, "SELECT last_item_id FROM batch_jobs WHERE job_id=1") if start is None else start
    st["start_after"] = last
    kill = kill or (lambda *a: None)
    while last < TOTAL:
        items = q(conn, "SELECT * FROM batch_items WHERE item_id > %s ORDER BY item_id LIMIT %s", (last, CHUNK))
        no, end = last // CHUNK + 1, items[-1]["item_id"]
        if strategy == "checkpoint_first":
            checkpoint(conn, end); kill(conn, no, 0, "between")
        conn.begin()
        for it in items:
            if apply_item(conn, it): st["applied"] += 1
            else: st["skipped"] += 1
            kill(conn, no, it["item_id"], "item")
        if strategy == "same_tx":
            checkpoint(conn, end)
        conn.commit()
        if strategy == "data_first":
            kill(conn, no, end, "between"); checkpoint(conn, end)
        last = end
    conn.close()
    return st


def killer(admin, test):
    def f(conn, *pos):
        if test(*pos):
            ex(admin, f"KILL CONNECTION {conn.thread_id()}"); time.sleep(0.1)
            conn.ping(reconnect=False)   # 끊긴 연결을 확인하면 예외가 난다
    return f


def outcome(admin):
    r = q(admin, """SELECT COUNT(*) AS targets, SUM(n = 0) AS missing, SUM(IF(n > 1, n - 1, 0)) AS duplicated, SUM(n) AS applied
                    FROM (SELECT b.item_id, COUNT(t.transfer_id) AS n FROM batch_items b LEFT JOIN transfers t ON t.request_key = b.request_key AND t.status='COMPLETED'
                          GROUP BY b.item_id) x""")[0]
    return {k: int(v) for k, v in r.items()} | {"check": check(admin)}


def crash_and_resume(admin, strategy, unique, test, full_restart=False):
    prepare(admin, unique)
    try:
        run_batch(strategy, killer(admin, test)); raise AssertionError("중단되지 않음")
    except pymysql.err.Error:
        pass
    time.sleep(0.2)
    saved = one(admin, "SELECT last_item_id FROM batch_jobs WHERE job_id=1")
    done = one(admin, "SELECT COUNT(*) FROM transfers WHERE request_key LIKE 'BATCH-1-%%'")
    with Timer() as t:
        st = run_batch(strategy, start=0 if full_restart else None)
    return {"checkpoint_after_crash": saved, "applied_before_resume": done, "resume": st, "resume_ms": round(t.ms, 1)} | outcome(admin)


def main():
    admin = connect(); make_items(admin)
    between = lambda no, item, where: no == KILL_CHUNK and where == "between"
    mid = lambda no, item, where: where == "item" and item == 1050
    out = {"total": TOTAL, "chunk": CHUNK, "amount": AMT, "strategies": {}}
    for name, args in {"checkpoint_first": ("checkpoint_first", True, between), "data_first_no_unique": ("data_first", False, between),
                       "data_first_unique": ("data_first", True, between), "same_tx": ("same_tx", True, mid)}.items():
        o = out["strategies"][name] = crash_and_resume(admin, *args); print(" ", name, o)

    out["random_kill"] = []
    import zlib
    for k in range(5):
        p = 1 + zlib.crc32(f"kill{k}".encode()) % TOTAL
        o = crash_and_resume(admin, "same_tx", True, lambda no, item, where, p=p: where == "item" and item == p)
        out["random_kill"].append({"kill_item": p} | o); print("  임의 중단", p, o["checkpoint_after_crash"], o["missing"], o["duplicated"], violations(o["check"]))

    # 중단 지점부터 재개 vs 처음부터 재실행 (둘 다 중복 방지 적용)
    late = lambda no, item, where: where == "item" and item == 1850
    out["recovery"] = {"kill_item": 1850, "resume_ms": [], "full_restart_ms": []}
    for r in range(ROUNDS):
        for full in ([False, True] if r % 2 else [True, False]):
            o = crash_and_resume(admin, "same_tx", True, late, full)
            assert not o["missing"] and not o["duplicated"] and not violations(o["check"])
            out["recovery"]["full_restart_ms" if full else "resume_ms"].append(o["resume_ms"])
    print("  복구 시간", out["recovery"])

    # 같은 요청 키로 두 번 (순차, 동시)
    out["duplicate_request"] = {}
    it = {"sender_account_id": 101, "receiver_account_id": 102, "amount": 30_000, "request_key": "REQ-0001"}
    for label, unique in (("no_unique", False), ("unique", True)):
        for how in ("sequential", "concurrent"):
            prepare(admin, unique); set_balance(admin, 101, 100_000); set_balance(admin, 102, 100_000)
            res = [None, None]
            def send(i, b=None):
                c = connect(autocommit=False)
                if b: b.wait()
                res[i] = apply_item(c, it); c.commit(); c.close()
            if how == "sequential":
                send(0); send(1)
            else:
                b = threading.Barrier(2); ts = [threading.Thread(target=send, args=(i, b)) for i in range(2)]
                [t.start() for t in ts]; [t.join() for t in ts]
            o = out["duplicate_request"][f"{label}_{how}"] = {"applied": res, "a": balance(admin, 101), "b": balance(admin, 102),
                "transfers": one(admin, "SELECT COUNT(*) FROM transfers WHERE request_key='REQ-0001'"), "check": check(admin)}
            print("  중복 요청", label, how, o)
    prepare(admin, True); reset(admin)
    save("04_batch", out)


if __name__ == "__main__":
    main()
