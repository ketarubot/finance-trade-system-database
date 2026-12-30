"""스키마와 가상 데이터를 만들고 환경 정보를 기록한다."""
import platform
from .common import *


def main():
    conn = connect(db=None)
    run_file(conn, "01_schema.sql")
    with Timer() as t:
        run_file(conn, "02_seed.sql")
    names = ["version", "innodb_buffer_pool_size", "innodb_flush_log_at_trx_commit", "sync_binlog", "transaction_isolation",
             "innodb_lock_wait_timeout", "innodb_deadlock_detect", "innodb_page_size", "innodb_redo_log_capacity", "log_bin",
             "version_compile_machine", "time_zone"]
    dist = q(conn, """SELECT IF(account_id<=4,'hot','normal') AS kind, COUNT(*) AS accounts, MIN(n) AS min_n, ROUND(AVG(n),1) AS avg_n, MAX(n) AS max_n
                      FROM (SELECT account_id, COUNT(*) n FROM account_transactions GROUP BY account_id) x GROUP BY kind""")
    save("00_environment", {
        "variables": {n: q(conn, "SHOW VARIABLES LIKE %s", (n,))[0]["Value"] for n in names},
        "runner_python": platform.python_version(), "machine": platform.machine(),
        "row_counts": {t_: one(conn, f"SELECT COUNT(*) FROM {t_}") for t_ in ("accounts", "transfers", "account_transactions")},
        "entries_per_account": dist, "seed_seconds": round(t.ms / 1000, 1), "integrity": check(conn)})


if __name__ == "__main__":
    main()
