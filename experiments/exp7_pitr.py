"""실험 7. WHERE를 빠뜨린 UPDATE 직전 시점으로 되돌린다."""
from .exp4_batch import apply_item
from .ha import *

ROUNDS, GOOD, LATER = 3, 500, 100
ACCIDENT = "UPDATE accounts SET balance = 1000000"


def send(conn, first, n):
    for i in range(first, first + n):
        apply_item(conn, item(i)); conn.commit()


def item(i):
    return {"sender_account_id": 1000 + i, "receiver_account_id": 5000 + i, "amount": 1000, "request_key": f"PITR-{i:05d}"}


def found(c, first, n):
    return one(c, "SELECT COUNT(*) FROM transfers WHERE request_key BETWEEN %s AND %s", (f"PITR-{first:05d}", f"PITR-{first + n - 1:05d}"))


def trial():
    for h in ("db1", "db2"): clean(h)
    a = connect("db1", autocommit=False); adm = connect("db1")
    dump_ms = host_do("dump")
    send(a, 1, GOOD)
    before = gtids(adm); changed = ex(adm, ACCIDENT); bad = one(adm, "SELECT GTID_SUBTRACT(@@GLOBAL.gtid_executed, %s)", (before,)).replace("\n", "")
    send(a, GOOD + 1, LATER)
    damaged = check(adm)

    b = connect("db2"); ex(b, "SET sql_log_bin = 0"); ex(b, "DROP DATABASE bank"); ex(b, "RESET BINARY LOGS AND GTIDS"); b.close()
    restore_ms = host_do("restore")
    b = follow(); backup_only = {"found": found(b, 1, GOOD), "check": check(b)}
    with Timer() as t:
        ex(b, f"START REPLICA UNTIL SQL_BEFORE_GTIDS = '{bad}'")
        wait_for(lambda: replica_status(b)["Replica_SQL_Running"] == "No", "사고 직전까지 재생", 60, .01)
    st = replica_status(b); assert not st["Last_SQL_Error"], st["Last_SQL_Error"]
    ex(b, "STOP REPLICA"); ex(b, "RESET REPLICA ALL")
    r = {"accident_rows": changed, "accident_gtid": bad, "damaged": damaged, "dump_ms": dump_ms, "restore_ms": restore_ms, "replay_ms": round(t.ms, 1),
         "backup_only": backup_only, "recovered": {"good": found(b, 1, GOOD), "later": found(b, GOOD + 1, LATER), "check": check(b)}}
    # 사고 뒤의 정상 이체는 요청 키로 찾아 다시 처리한다. 전체를 다시 보내도 처리된 요청은 건너뛴다
    c = connect("db2", autocommit=False); applied = 0
    for i in range(1, GOOD + LATER + 1):
        applied += apply_item(c, item(i)); c.commit()
    r["reprocessed"] = {"sent": GOOD + LATER, "applied": applied, "found": found(b, 1, GOOD + LATER), "check": check(b)}
    return r


def main():
    seed_both()
    out = {"good": GOOD, "later": LATER, "accident": ACCIDENT, "trials": []}
    for _ in range(ROUNDS):
        out["trials"].append(trial()); print(" ", out["trials"][-1], flush=True)
    save("07_pitr", out)


if __name__ == "__main__":
    main()
