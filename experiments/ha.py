"""실험 6과 7이 함께 쓰는 복제 구성과 도커 제어. 컨테이너 종료와 백업은 run.sh가 대신 실행한다."""
import socket, threading
from .common import *
from .common import connect as _connect

CTL = ROOT / "backup/ctl"


def connect(host="db1", **kw):
    return _connect(host=host, **kw)


def host_do(command, timeout=60):
    """run.sh에 도커 명령을 맡기고 끝날 때까지 기다린다. 걸린 시간(ms)을 돌려준다."""
    (CTL / "done").unlink(missing_ok=True)
    (CTL / "tmp").write_text(command); (CTL / "tmp").rename(CTL / "request")
    end = time.time() + timeout
    while not (CTL / "done").exists():
        if time.time() > end: raise TimeoutError(command)
        time.sleep(.02)
    r = (CTL / "done").read_text().split()
    if r[0] != "0": raise RuntimeError(f"{command}: {r}")
    return int(r[1])


def seed(host):
    c = connect(host, db=None)
    ex(c, "SET sql_log_bin = 0"); run_file(c, "01_schema.sql"); run_file(c, "02_seed.sql"); c.close()


def seed_both():
    ths = [threading.Thread(target=seed, args=(h,)) for h in ("db1", "db2")]
    [t.start() for t in ths]; [t.join() for t in ths]


def clean(host):
    """복제 정보를 지우고 두 서버를 같은 기준 데이터로 되돌린다."""
    c = connect(host)
    ex(c, "STOP REPLICA"); ex(c, "RESET REPLICA ALL")
    ex(c, "SET GLOBAL super_read_only = OFF"); ex(c, "SET GLOBAL read_only = OFF")
    ex(c, "SET GLOBAL rpl_semi_sync_source_enabled = OFF"); ex(c, "SET GLOBAL rpl_semi_sync_replica_enabled = OFF")
    ex(c, "SET sql_log_bin = 0"); reset(c)
    ex(c, "CREATE USER IF NOT EXISTS repl@'%%' IDENTIFIED BY %s", (os.environ["DB_PASSWORD"],))
    ex(c, "GRANT REPLICATION SLAVE ON *.* TO repl@'%'")
    ex(c, "RESET BINARY LOGS AND GTIDS"); c.close()


def follow(source="db1", replica="db2"):
    c = connect(replica)
    ex(c, "CHANGE REPLICATION SOURCE TO SOURCE_HOST=%s, SOURCE_USER='repl', SOURCE_PASSWORD=%s, SOURCE_AUTO_POSITION=1, GET_SOURCE_PUBLIC_KEY=1",
       (source, os.environ["DB_PASSWORD"]))
    return c


def replica_status(c):
    return q(c, "SHOW REPLICA STATUS")[0]


def wait_for(fn, what, timeout=30, step=.05):
    end = time.time() + timeout
    while not fn():
        if time.time() > end: raise TimeoutError(what)
        time.sleep(step)


def gtids(c):
    return one(c, "SELECT @@GLOBAL.gtid_executed").replace("\n", "")
