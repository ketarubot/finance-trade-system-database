"""실험 5. 복원한 DB가 원본과 같은지 확인한다. 백업과 복원은 run.sh가 mysqldump로 수행한다."""
import sys
from .common import *

TABLES = ["accounts", "transfers", "account_transactions", "opening_balances"]


def main():
    dump_ms, restore_ms = (int(x) for x in sys.argv[1:3])
    dbs = {}
    for db in ("bank", "bank_restore"):
        c = connect(db)
        dbs[db] = {"rows": {t: one(c, f"SELECT COUNT(*) FROM {t}") for t in TABLES},
                   "checksum": {t: q(c, f"CHECKSUM TABLE {t}")[0]["Checksum"] for t in TABLES},
                   "sum_balance": int(one(c, "SELECT SUM(balance) FROM accounts")), "sum_amount": int(one(c, "SELECT SUM(amount) FROM transfers")),
                   "constraints": one(c, "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA=%s", (db,)), "check": check(c)}
    same = dbs["bank"] == dbs["bank_restore"]
    out = {"dump_ms": dump_ms, "restore_ms": restore_ms, "file_mb": round((ROOT / "backup/bank.sql").stat().st_size / 2**20, 1), "identical": same, "databases": dbs}
    print(" ", out); save("05_restore", out)
    ex(connect(), "DROP DATABASE bank_restore")
    assert same


if __name__ == "__main__":
    main()
