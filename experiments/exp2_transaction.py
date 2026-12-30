"""실험 2. 이체 도중 오류가 났을 때 트랜잭션 유무와 오류 처리 방식에 따른 결과."""
from .common import *

A, B, GHOST = 101, 102, 999_999


class Interrupted(Exception):
    pass


class Rejected(Exception):
    pass


def steps(conn, s, r, amt, stop, log, strict):
    """출금 → 입금 → 이체 기록 → 입출금 내역. strict면 영향받은 행 수를 확인한다."""
    n = ex(conn, "UPDATE accounts SET balance = balance - %s WHERE account_id = %s AND balance >= %s", (amt, s, amt))
    log.append(["출금 UPDATE", n])
    if strict and n != 1:
        raise Rejected("잔액 부족")
    if stop:
        stop()
    n = ex(conn, "UPDATE accounts SET balance = balance + %s WHERE account_id = %s", (amt, r))
    log.append(["입금 UPDATE", n])
    if strict and n != 1:
        raise Rejected("수취 계좌 없음")
    record(conn, s, r, amt)
    log.append(["기록 INSERT", 3])


def attempt(mode, s, r, amt, stop=None, conn=None, log=None):
    """성공 여부와 오류 메시지를 돌려준다."""
    log = [] if log is None else log
    try:
        if mode != "none":
            conn.begin()
        steps(conn, s, r, amt, stop, log, strict=(mode == "rollback"))
        if mode != "none":
            conn.commit()
        return True, None
    except Interrupted as e:
        if mode == "commit_anyway":
            conn.commit()
        elif mode == "rollback":
            conn.rollback()
        err = str(e)
    except Rejected as e:
        conn.rollback(); err = str(e)
    except pymysql.err.MySQLError as e:
        err = f"ERROR {e.args[0]}"
        if e.args[0] in (2006, 2013) or conn._sock is None:   # 연결이 끊긴 경우: 서버가 알아서 롤백한다
            return False, "연결 끊김"
        if mode == "commit_anyway":
            conn.commit()        # 오류를 무시하고 커밋하는 잘못된 처리
        elif mode == "rollback":
            conn.rollback()
    if mode == "rollback":       # 실패 사유는 롤백이 끝난 뒤 따로 남긴다
        ex(conn, "INSERT INTO transfer_failures (sender_account_id, receiver_account_id, amount, reason, created_at) VALUES (%s,%s,%s,%s,NOW(6))",
           (s, r, amt, err))
    return False, err


MODES = ["none", "commit_anyway", "rollback"]
CASES = {"normal": (B, 30_000, False), "interrupted": (B, 30_000, True), "insufficient": (B, 500_000, False),
         "no_receiver": (GHOST, 30_000, False), "bad_amount": (B, -50_000, False)}


def single_cases(admin):
    out = {}
    for case, (recv, amt, kill) in CASES.items():
        out[case] = {}
        for mode in MODES:
            reset(admin); set_balance(admin, A, 100_000); set_balance(admin, B, 100_000)
            conn = connect(); cid = conn.thread_id(); log = []
            def stop():
                ex(admin, f"KILL CONNECTION {cid}"); time.sleep(0.3)
            ok, err = attempt(mode, A, recv, amt, stop if kill else None, conn, log)
            time.sleep(0.2 if kill else 0)
            chk = check(admin)
            out[case][mode] = {"success": ok, "error": err, "steps": log, "a": balance(admin, A), "b": balance(admin, B),
                "transfers": one(admin, "SELECT COUNT(*) FROM transfers WHERE transfer_id>%s", (SEED_TRANSFERS,)),
                "entries": one(admin, "SELECT COUNT(*) FROM account_transactions WHERE transfer_id>%s", (SEED_TRANSFERS,)),
                "failures": one(admin, "SELECT COUNT(*) FROM transfer_failures"), "check": chk}
            print(f"  {case:13}{mode:14} ok={ok!s:5} A={out[case][mode]['a']} B={out[case][mode]['b']} err={err} {chk}")
    return out


def workload(admin):
    """정상 800건에 오류 4종을 50건씩 섞은 1,000건."""
    out = {}
    for mode in MODES:
        reset(admin); conn = connect(); ok_n, reasons = 0, {}
        def stop():
            raise Interrupted("처리 중단")
        for i in range(1000):
            s, r, amt, st = 200 + i, 2000 + i, 10_000, None
            kind = i % 20
            if kind == 0: st = stop
            elif kind == 5: amt = 900_000_000
            elif kind == 10: r = GHOST
            elif kind == 15: amt = -10_000
            ok, err = attempt(mode, s, r, amt, st, conn)
            ok_n += ok
            if err: reasons[err] = reasons.get(err, 0) + 1
        out[mode] = {"reported_success": ok_n, "reported_failure": 1000 - ok_n, "reasons": reasons,
                     "saved_transfers": one(admin, "SELECT COUNT(*) FROM transfers WHERE transfer_id>%s", (SEED_TRANSFERS,)),
                     "failures_logged": one(admin, "SELECT COUNT(*) FROM transfer_failures"), "check": check(admin)}
        print(" ", mode, out[mode])
    return out


def main():
    admin = connect()
    save("02_transaction", {"initial_balance": 100_000, "single": single_cases(admin), "workload": workload(admin)})
    reset(admin)


if __name__ == "__main__":
    main()
