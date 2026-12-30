#!/usr/bin/env bash
# 전체 과정을 처음부터 끝까지 실행한다. 측정값이 서로 방해하지 않도록 차례로 실행한다.
# 일부만 실행하려면 단계 이름을 넘긴다. 예: ./run.sh failover pitr charts
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo ".env.example을 .env로 복사하고 비밀번호를 정해 주세요"; exit 1; }
HA="docker compose -f docker-compose.ha.yml"
run() { docker compose run --rm -T runner python -m "experiments.$@"; }
main_sql() { docker compose exec -T mysql sh -c "export MYSQL_PWD=\$MYSQL_ROOT_PASSWORD; $1"; }
now() { python3 -c 'import time; print(int(time.time()*1000))'; }
space() { [ "$(df -m . | awk 'NR==2{print $4}')" -gt 1024 ] || { echo "디스크 여유가 1GB보다 적어 멈춥니다"; exit 1; }; }

setup()       { echo "[준비] 스키마와 데이터"; run setup_db; }
index()       { echo "[실험 1] 조회 최적화"; run exp1_index; }
small() {
  echo "[실험 1] 메모리가 부족한 조건"
  docker compose --profile small up -d --wait mysql-small
  docker compose run --rm -T -e DB_HOST=mysql-small runner python -m experiments.exp1_index small
  docker compose --profile small rm -sf mysql-small; docker volume rm bank-lab_mysql-small-data >/dev/null
}
transaction() { echo "[실험 2] 이체 정합성"; run exp2_transaction; }
concurrency() { echo "[실험 3] 동시성"; run exp3_concurrency; }
batch()       { echo "[실험 4] 배치 재처리"; run exp4_batch; }
restore() {
  echo "[실험 5] 백업과 복원"
  local t0 t1 t2 t3
  t0=$(now); main_sql "mysqldump -uroot --single-transaction --set-gtid-purged=OFF bank" > backup/bank.sql; t1=$(now)
  main_sql "mysql -uroot -e 'DROP DATABASE IF EXISTS bank_restore; CREATE DATABASE bank_restore'"
  t2=$(now); main_sql "mysql -uroot bank_restore" < backup/bank.sql; t3=$(now)
  run exp5_verify_restore $((t1-t0)) $((t3-t2))
}

# 실험 6, 7은 서버를 강제로 끄거나 백업해야 하므로 컨테이너 안의 스크립트가 파일로 요청하면 여기서 실행한다
ha_sql() { $HA exec -T "$1" sh -c "export MYSQL_PWD=\$MYSQL_ROOT_PASSWORD; $2"; }
handle() {
  case "$1" in
    kill)    $HA kill -s KILL db1 ;;
    start)   $HA up -d --wait db1 ;;
    dump)    ha_sql db1 "mysqldump -uroot --single-transaction --set-gtid-purged=ON --databases bank" > backup/pitr.sql ;;
    restore) ha_sql db2 "mysql -uroot" < backup/pitr.sql ;;
  esac
}
ha() {
  local ctl=backup/ctl pid rc t0 cmd
  rm -rf $ctl; mkdir -p $ctl
  docker compose stop mysql; $HA up -d --wait db1 db2
  $HA run --rm -T runner python -m "experiments.$1" </dev/null & pid=$!
  while kill -0 $pid 2>/dev/null; do
    if [ -f $ctl/request ]; then
      cmd=$(cat $ctl/request); rm $ctl/request; t0=$(now); rc=0; handle "$cmd" >/dev/null 2>$ctl/err || rc=$?
      echo "$rc $(( $(now) - t0 ))" > $ctl/tmp2; mv $ctl/tmp2 $ctl/done
    fi
    sleep 0.02
  done
  rc=0; wait $pid || rc=$?
  $HA down -v; docker compose up -d --wait mysql
  return $rc
}
failover()    { echo "[실험 6] 서버 전환"; ha exp6_failover; }
pitr()        { echo "[실험 7] 시점 복구"; ha exp7_pitr; }
charts()      { echo "[그래프]"; run charts; }

mkdir -p backup
docker compose build -q runner
docker compose up -d --wait mysql
for stage in ${@:-setup index small transaction concurrency batch restore failover pitr charts}; do space; $stage; done
