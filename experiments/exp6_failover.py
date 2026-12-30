"""실험 6. 이체 도중 원본 서버가 죽었을 때 복제 서버로 자동 전환하고 유실을 확인한다."""
import itertools, threading, zlib
from .exp4_batch import apply_item
from .ha import *

ROUNDS, CLIENTS, NORMAL_SEC, CUT_SEC, AFTER_SEC = 3, 8, 2.0, 1.0, 1.0
INTERVAL, FAILS = .5, 3   # 0.5초마다 확인하고 3번 연속 실패하면 전환
MODES, CASES = ("async", "semisync"), ("healthy", "cut")


def promote(replica):
    """받아 둔 변경을 모두 적용한 뒤 쓰기를 허용한다."""
    c = connect("db2")
    ex(c, "STOP REPLICA IO_THREAD")
    got = replica_status(c)["Retrieved_Gtid_Set"].replace("\n", "")
    if got and one(c, "SELECT WAIT_FOR_EXECUTED_GTID_SET(%s, 30)", (got,)) != 0:
        raise RuntimeError("받은 변경을 적용하지 못함")
    ex(c, "STOP REPLICA"); ex(c, "RESET REPLICA ALL")
    ex(c, "SET GLOBAL super_read_only = OFF"); ex(c, "SET GLOBAL read_only = OFF"); c.close()


def trial(mode, case, tag):
    for h in ("db1", "db2"): clean(h)
    a, b = connect("db1"), follow()
    if mode == "semisync":
        ex(a, "SET GLOBAL rpl_semi_sync_source_timeout = 3600000"); ex(a, "SET GLOBAL rpl_semi_sync_source_enabled = ON")
        ex(b, "SET GLOBAL rpl_semi_sync_replica_enabled = ON")
    ex(b, "SET GLOBAL super_read_only = ON"); ex(b, "START REPLICA")
    wait_for(lambda: replica_status(b)["Replica_IO_Running"] == "Yes" and replica_status(b)["Replica_SQL_Running"] == "Yes", "복제 시작")
    if mode == "semisync":
        wait_for(lambda: status(a, "Rpl_semi_sync_source_clients") == 1, "반동기 연결")
        assert q(a, "SHOW STATUS LIKE 'Rpl_semi_sync_source_status'")[0]["Value"] == "ON"

    ip = {h: socket.gethostbyname(h) for h in ("db1", "db2")}
    primary, stop, dead = [ip["db1"]], threading.Event(), [None]
    acked, errs, now = [], [], time.perf_counter   # acked: (키, 시각, 서버, 이미 처리된 요청이었는가)

    def client(i):
        conn, where = None, None
        try:
            for j in itertools.count():
                h = zlib.crc32(f"{tag}-{i}-{j}".encode())
                s = 1000 + h % 5000; it = {"sender_account_id": s, "receiver_account_id": s + 1 + h % 97, "amount": 1000, "request_key": f"{tag}-{i}-{j:06d}"}
                while True:   # 응답을 받지 못한 이체는 같은 요청 키로 다시 보낸다
                    if stop.is_set(): return
                    try:
                        if conn is None or where != primary[0]:
                            where = primary[0]; conn = connect(where, autocommit=False, connect_timeout=1, read_timeout=5)
                        fresh = apply_item(conn, it); conn.commit()
                        acked.append((it["request_key"], now(), where, not fresh)); break
                    except (pymysql.err.OperationalError, pymysql.err.InterfaceError, pymysql.err.InternalError) as e:
                        if isinstance(e, pymysql.err.OperationalError) and e.args[0] == 1213: conn.rollback(); continue
                        if killed.is_set() and dead[0] is None: dead[0] = now()
                        conn = None; time.sleep(.02)
        except Exception as e:
            errs.append(repr(e))

    failover = {}
    def monitor():
        fails = 0
        while not stop.is_set():
            t = now()
            try:
                c = connect(ip["db1"], connect_timeout=1, read_timeout=1); one(c, "SELECT 1"); c.close(); fails = 0
            except pymysql.err.MySQLError:
                fails += 1
                if fails == FAILS:
                    failover["detected"] = now(); promote("db2"); failover["promoted"] = now(); primary[0] = ip["db2"]; return
            time.sleep(max(0, INTERVAL - (now() - t)))

    killed = threading.Event()
    ts = [threading.Thread(target=client, args=(i,)) for i in range(CLIENTS)] + [threading.Thread(target=monitor)]
    t0 = now(); [t.start() for t in ts]; time.sleep(NORMAL_SEC); t1 = now()
    if case == "cut":
        ex(b, "STOP REPLICA IO_THREAD"); t_cut = now(); time.sleep(CUT_SEC)
    else:
        t_cut = None
    t_kill = now(); killed.set(); host_do("kill"); a.close()
    wait_for(lambda: any(x[2] == ip["db2"] for x in acked) or errs, "전환 뒤 첫 이체", 60, .01)
    time.sleep(AFTER_SEC); stop.set(); [t.join() for t in ts]
    if errs: raise RuntimeError(errs)

    old = [k for k, t, w, _ in acked if w == ip["db1"]]; new = [x for x in acked if x[2] == ip["db2"]]
    c = connect("db2")
    saved = {r["request_key"]: r["n"] for r in q(c, "SELECT request_key, COUNT(*) n FROM transfers WHERE request_key LIKE %s GROUP BY request_key", (tag + "-%",))}
    start = dead[0] or t_kill
    r = {"acked_before_kill": len(old), "lost": sum(k not in saved for k in old), "duplicated": sum(n - 1 for n in saved.values()),
         "acked_after_failover": len(new), "retried_already_saved": sum(x[3] for x in new),
         "tps_normal": round(sum(t0 <= t < t1 for _, t, w, _ in acked if w == ip["db1"]) / (t1 - t0), 1),
         "acked_during_cut": sum(t_cut < t <= t_kill for _, t, w, _ in acked) if t_cut else None,
         "downtime_s": round(min(x[1] for x in new) - start, 2), "detect_s": round(failover["detected"] - start, 2),
         "promote_s": round(failover["promoted"] - failover["detected"], 3), "check": check(c)}
    c.close(); b.close(); host_do("start", 90)
    return r


def main():
    seed_both()
    out = {"config": {"rounds": ROUNDS, "clients": CLIENTS, "interval_s": INTERVAL, "fails": FAILS, "normal_s": NORMAL_SEC, "cut_s": CUT_SEC}, "trials": {f"{m}_{c}": [] for m in MODES for c in CASES}}
    for r in range(ROUNDS):
        plan = [(m, c) for m in MODES for c in CASES]
        for m, c in plan[r % 4:] + plan[:r % 4]:
            o = trial(m, c, f"HA{r}{m[0]}{c[0]}"); out["trials"][f"{m}_{c}"].append(o); print(" ", r, m, c, o, flush=True)
    save("06_failover", out)


if __name__ == "__main__":
    main()
