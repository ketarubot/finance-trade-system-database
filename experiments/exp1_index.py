"""실험 1. 인덱스 상태별 조회 성능, 저장 공간, INSERT 비용."""
import sys
from .common import *

STATES = {
    "none": None,
    "single": "(account_id)",
    "composite": "(account_id, created_at)",
    "covering": "(account_id, created_at, direction, amount)",
}
QUERY = ("SELECT entry_id, direction, amount, created_at FROM tx_lab "
         "WHERE account_id = %s ORDER BY created_at DESC LIMIT 50")
WARMUP, RUNS, INSERT_ROUNDS, NEW_ROWS = 5, 30, 5, 20_000
SPREAD, SMALL_MB = 100, 8   # 돌아가며 조회할 일반 계좌 수, 메모리가 부족한 조건의 버퍼 풀 크기


def build(conn, state):
    """외래 키가 없는 실험용 테이블을 같은 데이터로 새로 만든다."""
    ex(conn, "DROP TABLE IF EXISTS tx_lab")
    ex(conn, """CREATE TABLE tx_lab (
        entry_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY, transfer_id BIGINT NOT NULL, account_id INT NOT NULL,
        direction ENUM('DEBIT','CREDIT') NOT NULL, amount DECIMAL(15,2) NOT NULL, created_at DATETIME(6) NOT NULL)""")
    ex(conn, "INSERT INTO tx_lab SELECT * FROM account_transactions ORDER BY entry_id")
    if STATES[state]:
        ex(conn, f"ALTER TABLE tx_lab ADD INDEX idx_lab {STATES[state]}")
    ex(conn, "ANALYZE TABLE tx_lab")


def page_requests(conn, mon, sql, account):
    """쿼리 1회가 버퍼 풀에 요청한 페이지 수."""
    before = status(mon, "Innodb_buffer_pool_read_requests"); q(conn, sql, (account,))
    return status(mon, "Innodb_buffer_pool_read_requests") - before


def measure_query(conn, mon, account):
    tid = one(conn, "SELECT THREAD_ID FROM performance_schema.threads WHERE PROCESSLIST_ID = CONNECTION_ID()")
    server, examined, rows = [], None, None
    for i in range(WARMUP + RUNS):
        rows = len(q(conn, QUERY, (account,)))
        s = q(mon, "SELECT TIMER_WAIT/1e9 AS ms, ROWS_EXAMINED AS ex, SQL_TEXT AS s FROM performance_schema.events_statements_history "
                   "WHERE THREAD_ID=%s ORDER BY EVENT_ID DESC LIMIT 1", (tid,))[0]
        assert "tx_lab" in s["s"]
        if i >= WARMUP:
            server.append(float(s["ms"])); examined = int(s["ex"])
    # 스토리지 엔진이 실제로 읽은 행 수 (서버 계층의 ROWS_EXAMINED와 다를 수 있다)
    before = status(mon, "Innodb_rows_read"); q(conn, QUERY, (account,)); engine = status(mon, "Innodb_rows_read") - before
    pages = {n: page_requests(conn, mon, QUERY.replace("LIMIT 50", f"LIMIT {n}"), account) for n in (50, 500)}
    explain = q(conn, "EXPLAIN " + QUERY, (account,))[0]
    analyze = one(conn, "EXPLAIN ANALYZE " + QUERY, (account,))
    return {"median_ms": round(med(server), 4), "min_ms": round(min(server), 4), "max_ms": round(max(server), 4),
            "rows_examined": examined, "innodb_rows_read": engine, "page_requests_by_limit": pages, "rows_returned": rows, "explain_type": explain["type"], "explain_key": explain["key"],
            "explain_extra": explain["Extra"], "explain_analyze": analyze, "samples_ms": server}


def measure_disk(conn, mon, accounts):
    """계좌마다 한 번씩 조회하면서 시간과 디스크에서 읽은 페이지 수를 잰다."""
    tid = one(conn, "SELECT THREAD_ID FROM performance_schema.threads WHERE PROCESSLIST_ID = CONNECTION_ID()")
    times, pages = [], []
    for i, a in enumerate(accounts[:WARMUP] + accounts):
        before = status(mon, "Innodb_pages_read"); q(conn, QUERY, (a,)); read = status(mon, "Innodb_pages_read") - before
        ms = one(mon, "SELECT TIMER_WAIT/1e9 FROM performance_schema.events_statements_history WHERE THREAD_ID=%s ORDER BY EVENT_ID DESC LIMIT 1", (tid,))
        if i >= WARMUP:
            times.append(float(ms)); pages.append(read)
    return {"median_ms": round(med(times), 4), "p95_ms": round(pct(times, .95), 4), "disk_pages": med(pages), "samples_ms": times, "samples_pages": pages}


def disk_accounts(conn):
    """집중 계좌 1개를 반복 조회하는 경우와 일반 계좌 여러 개를 돌아가며 조회하는 경우."""
    normal = [r["account_id"] for r in q(conn, "SELECT account_id FROM accounts WHERE account_id>4 ORDER BY CRC32(account_id) LIMIT %s", (SPREAD,))]
    return {"hot": [1] * RUNS, "normal": normal}


def resize(conn, mb):
    ex(conn, f"SET GLOBAL innodb_buffer_pool_size = {mb * 2**20}")
    for _ in range(300):
        time.sleep(.2)   # 크기는 백그라운드에서 바뀐다
        s = q(conn, "SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_resize_status'")[0]["Value"]
        if s.startswith(("Completed", "Size did not change")) and abs(one(conn, "SELECT @@innodb_buffer_pool_size") / 2**20 - mb) <= 2: break
    else:
        raise RuntimeError(s)
    return status(conn, "Innodb_buffer_pool_pages_total")


def small():
    """데이터가 메모리에 다 들어가지 않는 서버에서 같은 조회를 측정한다."""
    conn = connect(db=None); run_file(conn, "01_schema.sql"); run_file(conn, "02_seed.sql"); conn.close()
    conn, mon = connect(), connect(); acc = disk_accounts(conn)
    out = {"buffer_pool_mb": SMALL_MB, "spread": SPREAD, "states": {}}
    for state in STATES:
        resize(conn, 256); build(conn, state); out["pool_pages"] = resize(conn, SMALL_MB)
        o = out["states"][state] = {k: measure_disk(conn, mon, a) for k, a in acc.items()}
        print(f"  {state:10}", {k: (v["median_ms"], v["disk_pages"]) for k, v in o.items()})
    save("01b_small_memory", out)


def main():
    if sys.argv[1:] == ["small"]:
        return small()
    conn, mon = connect(), connect(); disk_acc = disk_accounts(conn)
    # 일반 계좌는 거래 건수가 중앙값인 계좌, 집중 계좌는 1번
    counts = q(conn, "SELECT account_id, COUNT(*) n FROM account_transactions WHERE account_id>4 GROUP BY account_id ORDER BY n, account_id")
    normal = counts[len(counts) // 2]
    accounts = {"normal": normal["account_id"], "hot": 1}
    out = {"query": QUERY, "accounts": {"normal": normal, "hot": {"account_id": 1, "n": one(conn, "SELECT COUNT(*) FROM account_transactions WHERE account_id=1")}},
           "runs": RUNS, "insert_rows": NEW_ROWS, "insert_rounds": INSERT_ROUNDS, "states": {s: {"index": d, "insert_ms": []} for s, d in STATES.items()}}

    ex(conn, "DROP TABLE IF EXISTS tx_new")
    ex(conn, f"""CREATE TABLE tx_new AS SELECT entry_id, transfer_id, 1 + MOD(CRC32(entry_id), 10000) AS account_id, direction, amount,
                 created_at + INTERVAL 200 DAY AS created_at FROM account_transactions WHERE entry_id <= {NEW_ROWS}""")
    order = list(STATES)
    for r in range(INSERT_ROUNDS):
        for state in order[r % 4:] + order[:r % 4]:  # 라운드마다 순서를 돌려 순서 효과를 줄인다
            build(conn, state)
            o = out["states"][state]
            if r == 0:
                o["show_index"] = [(i["Key_name"], i["Seq_in_index"], i["Column_name"]) for i in q(conn, "SHOW INDEX FROM tx_lab")]
                sizes = {i["index_name"]: int(i["b"]) for i in q(conn, """SELECT index_name AS index_name, stat_value*@@innodb_page_size AS b
                    FROM mysql.innodb_index_stats WHERE database_name='bank' AND table_name='tx_lab' AND stat_name='size'""")}
                o["table_mb"] = round(sizes["PRIMARY"] / 2**20, 2)
                o["index_mb"] = round(sizes.get("idx_lab", 0) / 2**20, 2)
                for kind, acc in accounts.items():
                    o[kind] = measure_query(conn, mon, acc)
                o["disk"] = {k: measure_disk(conn, mon, a) for k, a in disk_acc.items()}
            with Timer() as t:
                n = ex(conn, "INSERT INTO tx_lab (transfer_id, account_id, direction, amount, created_at) "
                             "SELECT transfer_id, account_id, direction, amount, created_at FROM tx_new ORDER BY entry_id")
            assert n == NEW_ROWS
            o["insert_ms"].append(round(t.ms, 1))
    for s, o in out["states"].items():
        o["insert_median_ms"] = med(o["insert_ms"])
        print(f"  {s:10} hot={o['hot']['median_ms']}ms/{o['hot']['rows_examined']}/{o['hot']['innodb_rows_read']} normal={o['normal']['median_ms']}ms/{o['normal']['rows_examined']}/{o['normal']['innodb_rows_read']} "
              f"idx={o['index_mb']}MB insert={o['insert_median_ms']}ms")
    ex(conn, "DROP TABLE tx_lab"); ex(conn, "DROP TABLE tx_new")
    save("01_index", out)


if __name__ == "__main__":
    main()
