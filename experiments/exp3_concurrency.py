"""실험 3. 동시 출금(A), 데드락(B), 인덱스와 잠금 범위(C)."""
import sys, threading
from .common import *

ROUNDS = 12   # 방식 수 4와 6의 공배수라 실행 순서가 고르게 돌아간다. 여기에 버리는 준비 실행 1회를 더한다


class Insufficient(Exception):
    pass


# ---------- A. 같은 계좌에서 동시에 출금 ----------
def withdraw(conn, mode, s, r, amt, think, info):
    """think: 잔액 확인과 변경 사이에 걸리는 시간(초)."""
    def timed(fn):
        with Timer() as t:
            v = fn()
        info["wait_ms"] = max(info.get("wait_ms", 0), t.ms)
        return v
    if mode != "no_tx":
        conn.begin()
    try:
        if mode == "conditional":
            time.sleep(think)
            if timed(lambda: ex(conn, "UPDATE accounts SET balance = balance - %s WHERE account_id=%s AND balance >= %s", (amt, s, amt))) != 1:
                raise Insufficient
        else:
            lock = " FOR UPDATE" if mode == "for_update" else ""
            bal = timed(lambda: one(conn, "SELECT balance FROM accounts WHERE account_id=%s" + lock, (s,)))
            time.sleep(think)
            if bal < amt:
                raise Insufficient
            # 프로그램이 계산한 값을 그대로 저장한다
            timed(lambda: ex(conn, "UPDATE accounts SET balance=%s WHERE account_id=%s", (bal - amt, s)))
        ex(conn, "UPDATE accounts SET balance = balance + %s WHERE account_id=%s", (amt, r))
        record(conn, s, r, amt)
        if mode != "no_tx":
            conn.commit()
        return True
    except Insufficient:
        if mode != "no_tx":
            conn.rollback()
        return False


W_MODES = ["no_tx", "tx_plain", "for_update", "conditional"]


def run_threads(n, fn):
    barrier, errs = threading.Barrier(n), []
    def wrap(i):
        c = connect()
        try:
            barrier.wait(); fn(i, c)
        except Exception as e:
            errs.append(repr(e))
        finally:
            c.close()
    ts = [threading.Thread(target=wrap, args=(i,)) for i in range(n)]
    with Timer() as t:
        [x.start() for x in ts]; [x.join() for x in ts]
    if errs:
        raise RuntimeError(errs)
    return t.ms / 1000


def part_a(admin):
    out = {"two_sessions": {}, "load": {}}
    for mode in W_MODES:
        reset(admin); set_balance(admin, 101, 100_000)
        res = [None, None]
        def f(i, c):
            info = {}; ok = withdraw(c, mode, 101, 201 + i, 70_000, 0.2, info); res[i] = {"success": ok, "max_statement_ms": round(info["wait_ms"], 1)}
        run_threads(2, f)
        paid = int(one(admin, "SELECT COALESCE(SUM(amount),0) FROM account_transactions WHERE account_id=101 AND direction='DEBIT' AND transfer_id>%s", (SEED_TRANSFERS,)))
        out["two_sessions"][mode] = {"sessions": res, "final_balance": balance(admin, 101), "paid_out": paid, "check": check(admin)}
        print("  2세션", mode, out["two_sessions"][mode])

    threads, per, amt, start = 16, 50, 1_000, 500_000   # 800건 요청, 500건만 감당 가능한 잔액
    out["load_config"] = {"threads": threads, "requests": threads * per, "amount": amt, "initial_balance": start, "affordable": start // amt, "rounds": ROUNDS}
    out["load"] = {m: [] for m in W_MODES}
    for r in range(-1, ROUNDS):
        for mode in W_MODES[r % 4:] + W_MODES[:r % 4]:
            reset(admin); set_balance(admin, 101, start)
            ok, lat = [0] * threads, [[] for _ in range(threads)]
            w0 = status(admin, "Innodb_row_lock_time")
            def f(i, c):
                for _ in range(per):
                    with Timer() as t:
                        ok[i] += withdraw(c, mode, 101, 201 + i, amt, 0, {})
                    lat[i].append(t.ms)
            sec = run_threads(threads, f)
            allat = [x for l in lat for x in l]; chk = check(admin)
            if r < 0: continue
            out["load"][mode].append({"success": sum(ok), "rejected": threads * per - sum(ok), "seconds": round(sec, 3), "tps": round(sum(ok) / sec, 1),
                "p50_ms": round(pct(allat, .5), 2), "p95_ms": round(pct(allat, .95), 2), "lock_wait_ms": status(admin, "Innodb_row_lock_time") - w0,
                "final_balance": balance(admin, 101), "money_created": chk["total_diff"], "check": chk})
    for m, rs in out["load"].items():
        print("  부하 ", m, [(r["success"], r["tps"], r["money_created"], r["p95_ms"]) for r in rs])
    tps = lambda m: [r["tps"] for r in out["load"][m]]
    out["ratio"] = {"conditional_vs_for_update": ratio_ci(tps("conditional"), tps("for_update"))}; print("  비율", out["ratio"])
    save("03a_withdraw", out)


# ---------- B. 데드락 ----------
WORK = 0.01  # 외부 작업을 흉내 낸 10ms

def transfer(conn, mode, s, r, amt):
    if mode == "ordered_work_outside":
        time.sleep(WORK)
    conn.begin()
    if mode == "insert_first":         # 기록을 먼저 넣으면 외래 키 검사로 두 계좌에 공유 잠금이 걸린다
        record(conn, s, r, amt)
    ids = (s, r) if mode.startswith("unordered") else tuple(sorted((s, r)))
    for a in ids:
        one(conn, "SELECT balance FROM accounts WHERE account_id=%s FOR UPDATE", (a,))
    if mode == "ordered_work_inside":
        time.sleep(WORK)
    ex(conn, "UPDATE accounts SET balance = balance - %s WHERE account_id=%s", (amt, s))
    ex(conn, "UPDATE accounts SET balance = balance + %s WHERE account_id=%s", (amt, r))
    if mode != "insert_first":
        record(conn, s, r, amt)
    conn.commit()


B_MODES = ["unordered", "unordered_retry", "insert_first", "ordered", "ordered_work_inside", "ordered_work_outside"]


def part_b(admin):
    out = {"two_sessions": {}, "load": {m: [] for m in B_MODES}}
    for mode in ("unordered", "ordered"):
        reset(admin); res = [None, None]
        def f(i, c):
            s, r = (101, 102) if i == 0 else (102, 101)
            order = (s, r) if mode == "unordered" else (101, 102)
            c.begin()
            try:
                one(c, "SELECT balance FROM accounts WHERE account_id=%s FOR UPDATE", (order[0],))
                time.sleep(0.3)
                with Timer() as t:
                    one(c, "SELECT balance FROM accounts WHERE account_id=%s FOR UPDATE", (order[1],))
                ex(c, "UPDATE accounts SET balance = balance - 1000 WHERE account_id=%s", (s,))
                ex(c, "UPDATE accounts SET balance = balance + 1000 WHERE account_id=%s", (r,))
                record(c, s, r, 1000); c.commit(); res[i] = "COMMIT"
            except pymysql.err.OperationalError as e:
                c.rollback(); res[i] = f"ERROR {e.args[0]}: {e.args[1]}"
        run_threads(2, f)
        out["two_sessions"][mode] = {"sessions": res, "check": check(admin)}
        if mode == "unordered":
            txt = q(admin, "SHOW ENGINE INNODB STATUS")[0]["Status"]
            i = txt.find("LATEST DETECTED DEADLOCK"); (RAW / "03b_deadlock_log.txt").write_text(txt[i:txt.find("TRANSACTIONS\n---", i)])
        print("  2세션", mode, res)

    threads, per, pool, max_retry = 16, 50, 10, 5
    out["load_config"] = {"threads": threads, "requests": threads * per, "accounts": pool, "max_retry": max_retry, "work_ms": WORK * 1000, "rounds": ROUNDS}
    import zlib
    def pair(i, j):
        a = zlib.crc32(f"a{i}-{j}".encode()) % pool; b = zlib.crc32(f"b{i}-{j}".encode()) % (pool - 1)
        return 101 + a, 101 + (b if b < a else b + 1)
    n = len(B_MODES)
    for r in range(-1, ROUNDS):
        for mode in B_MODES[r % n:] + B_MODES[:r % n]:
            reset(admin)
            ok, dead, lat = [0] * threads, [0] * threads, [[] for _ in range(threads)]
            w0, d0, k0 = status(admin, "Innodb_row_lock_time"), deadlock_counter(admin), status(admin, "Innodb_row_lock_waits")
            def f(i, c):
                for j in range(per):
                    with Timer() as t:
                        for k in range(1 + (max_retry if mode == "unordered_retry" else 0)):
                            try:
                                transfer(c, mode, *pair(i, j), 1000); ok[i] += 1; break
                            except pymysql.err.OperationalError as e:
                                c.rollback()
                                if e.args[0] != 1213: raise
                                dead[i] += 1; time.sleep(0.002 * (k + 1))
                    lat[i].append(t.ms)
            sec = run_threads(threads, f); al = [x for l in lat for x in l]
            if r < 0: continue
            out["load"][mode].append({"success": sum(ok), "failed": threads * per - sum(ok), "deadlocks": sum(dead), "deadlocks_innodb": deadlock_counter(admin) - d0,
                "seconds": round(sec, 3), "tps": round(sum(ok) / sec, 1), "p50_ms": round(pct(al, .5), 2), "p95_ms": round(pct(al, .95), 2),
                "lock_wait_ms": status(admin, "Innodb_row_lock_time") - w0, "lock_waits": status(admin, "Innodb_row_lock_waits") - k0, "check": check(admin)})
    for m, rs in out["load"].items():
        print("  부하 ", m, [(r["success"], r["deadlocks"], r["tps"], r["p95_ms"], r["lock_wait_ms"], violations(r["check"])) for r in rs])
    tps = lambda m: [r["tps"] for r in out["load"][m]]
    out["ratio"] = {"ordered_vs_unordered": ratio_ci(tps("ordered"), tps("unordered")), "outside_vs_inside": ratio_ci(tps("ordered_work_outside"), tps("ordered_work_inside"))}; print("  비율", out["ratio"])
    save("03b_deadlock", out)


# ---------- C. 인덱스와 잠금 범위 ----------
def part_c(admin):
    out = {}
    ex(admin, "DROP TABLE IF EXISTS lock_lab")
    ex(admin, "CREATE TABLE lock_lab (transfer_id BIGINT PRIMARY KEY, sender_account_id INT NOT NULL, status VARCHAR(10) NOT NULL)")
    ex(admin, "INSERT INTO lock_lab SELECT transfer_id, sender_account_id, status FROM transfers WHERE transfer_id <= 10000")
    target = one(admin, "SELECT sender_account_id FROM lock_lab WHERE sender_account_id>4 GROUP BY sender_account_id ORDER BY COUNT(*) DESC, 1 LIMIT 1")
    other = q(admin, "SELECT transfer_id, sender_account_id FROM lock_lab WHERE sender_account_id > %s + 100 ORDER BY transfer_id DESC LIMIT 1", (target,))[0]
    sql = "UPDATE lock_lab SET status='HOLD' WHERE sender_account_id = %s"
    for state in ("no_index", "index"):
        if state == "index":
            ex(admin, "ALTER TABLE lock_lab ADD INDEX idx_sender (sender_account_id)")
        ex(admin, "ANALYZE TABLE lock_lab")
        a, b = connect(), connect()
        a.begin(); n = ex(a, sql, (target,))
        locks = q(admin, "SELECT COALESCE(index_name,'(table)') AS index_name, lock_type AS lock_type, lock_mode AS lock_mode, COUNT(*) AS n "
                         "FROM performance_schema.data_locks WHERE object_name='lock_lab' GROUP BY 1,2,3 ORDER BY 1,2,3")
        ex(b, "SET innodb_lock_wait_timeout = 2")
        with Timer() as t:
            try:
                ex(b, "UPDATE lock_lab SET status='OTHER' WHERE transfer_id = %s", (other["transfer_id"],)); res = "성공"
            except pymysql.err.OperationalError as e:
                res = f"ERROR {e.args[0]}"
        b.rollback(); a.rollback()
        ex(admin, "UPDATE lock_lab SET status='COMPLETED'")
        out[state] = {"updated_rows": n, "locks": locks, "row_locks": sum(l["n"] for l in locks if l["lock_type"] == "RECORD"),
                      "other_session": {"target": other, "result": res, "ms": round(t.ms, 1)}, "explain": q(admin, "EXPLAIN " + sql, (target,))}
        print(" ", state, out[state])
    out["sql"], out["target"], out["table_rows"] = sql, target, 10000
    ex(admin, "DROP TABLE lock_lab")
    save("03c_lock_range", out)


def main():
    admin = connect()
    for p in (sys.argv[1:] or ["a", "b", "c"]):
        {"a": part_a, "b": part_b, "c": part_c}[p](admin)
        reset(admin)


if __name__ == "__main__":
    main()
