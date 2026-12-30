"""모든 실험이 함께 쓰는 접속, 초기화, 정합성 검사, 저장 함수."""
import json, os, random, statistics, time
from decimal import Decimal
from pathlib import Path
import pymysql

ROOT = Path(__file__).resolve().parent.parent
RAW, SQL = ROOT / "results/raw", ROOT / "sql"
SEED_TRANSFERS = 200_000


def connect(db="bank", autocommit=True, host=None, **kw):
    return pymysql.connect(host=host or os.environ["DB_HOST"], user="root", password=os.environ["DB_PASSWORD"],
                           database=db, autocommit=autocommit, charset="utf8mb4", **kw)


def q(conn, sql, args=None):
    with conn.cursor(pymysql.cursors.DictCursor) as c:
        c.execute(sql, args)
        return list(c.fetchall())


def one(conn, sql, args=None):
    return next(iter(q(conn, sql, args)[0].values()))


def ex(conn, sql, args=None):
    """실행 후 영향받은 행 수를 돌려준다."""
    with conn.cursor() as c:
        return c.execute(sql, args)


def run_file(conn, name):
    text = "\n".join(l for l in (SQL / name).read_text().splitlines() if not l.strip().startswith("--"))
    for stmt in text.split(";"):
        if stmt.strip():
            ex(conn, stmt)


CHECK_SQL = (SQL / "03_integrity_check.sql").read_text().rstrip().rstrip(";")


def check(conn):
    row = q(conn, CHECK_SQL)[0]
    return {k: int(v) for k, v in row.items()}


def violations(chk):
    """위반 종류 중 0이 아닌 항목 수."""
    return sum(1 for v in chk.values() if v)


def reset(conn):
    run_file(conn, "04_reset.sql")


def set_balance(conn, account_id, balance):
    """실험용으로 잔액을 바꾸되 최초 잔액도 같은 만큼 옮겨 정합성 기준을 유지한다."""
    cur = one(conn, "SELECT balance FROM accounts WHERE account_id=%s", (account_id,))
    ex(conn, "UPDATE opening_balances SET balance = balance + %s WHERE account_id=%s", (Decimal(balance) - cur, account_id))
    ex(conn, "UPDATE accounts SET balance = %s WHERE account_id=%s", (balance, account_id))


def balance(conn, account_id):
    return int(one(conn, "SELECT balance FROM accounts WHERE account_id=%s", (account_id,)))


def status(conn, name):
    return int(q(conn, "SHOW GLOBAL STATUS LIKE %s", (name,))[0]["Value"])


def deadlock_counter(conn):
    return int(one(conn, "SELECT count FROM information_schema.INNODB_METRICS WHERE name='lock_deadlocks'"))


def record(conn, sender, receiver, amount, key=None):
    """이체 1건과 출금·입금 내역을 저장한다."""
    with conn.cursor() as c:
        c.execute("INSERT INTO transfers (request_key, sender_account_id, receiver_account_id, amount, status, created_at)"
                  " VALUES (%s,%s,%s,%s,'COMPLETED',NOW(6))", (key, sender, receiver, amount))
        tid = c.lastrowid
        entries(conn, tid, sender, receiver, amount)
    return tid


def entries(conn, tid, sender, receiver, amount):
    ex(conn, "INSERT INTO account_transactions (transfer_id, account_id, direction, amount, created_at)"
             " VALUES (%s,%s,'DEBIT',%s,NOW(6)), (%s,%s,'CREDIT',%s,NOW(6))",
       (tid, sender, amount, tid, receiver, amount))


def med(xs):
    return statistics.median(xs) if xs else None


def ratio_ci(a, b, reps=10_000):
    """같은 회차끼리 짝지은 비율 a/b의 중앙값과 부트스트랩 95% 신뢰 구간."""
    rs, rnd = [x / y for x, y in zip(a, b, strict=True)], random.Random(1)
    ms = sorted(statistics.median(rnd.choices(rs, k=len(rs))) for _ in range(reps))
    return {"ratio": med(rs), "low": ms[int(reps * .025)], "high": ms[int(reps * .975) - 1], "rounds": len(rs)}


def quartiles(xs):
    """사분위 범위(25%, 75% 지점)."""
    lo, _, hi = statistics.quantiles(xs, n=4, method="inclusive")
    return lo, hi


def pct(xs, p):
    s = sorted(xs)
    return s[min(len(s) - 1, int(len(s) * p))] if s else None


def save(name, data):
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, default=lambda v: float(v) if isinstance(v, Decimal) else str(v)))
    print(f"  저장: results/raw/{name}.json", flush=True)


class Timer:
    def __enter__(self):
        self.t = time.perf_counter(); return self
    def __exit__(self, *a):
        self.ms = (time.perf_counter() - self.t) * 1000
