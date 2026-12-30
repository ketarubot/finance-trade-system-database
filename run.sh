#!/usr/bin/env bash
# 전체 과정을 처음부터 끝까지 실행한다. 측정값이 서로 방해하지 않도록 차례로 실행한다.
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo ".env.example을 .env로 복사하고 비밀번호를 정해 주세요"; exit 1; }
run() { docker compose run --rm -T runner python -m "experiments.$@"; }
sql() { docker compose exec -T mysql sh -c "export MYSQL_PWD=\$MYSQL_ROOT_PASSWORD; $1"; }
now() { python3 -c 'import time; print(int(time.time()*1000))'; }

docker compose build -q runner
docker compose up -d --wait mysql
echo "[준비] 스키마와 데이터";        run setup_db
echo "[실험 1] 조회 최적화";          run exp1_index
echo "[실험 2] 이체 정합성";          run exp2_transaction
echo "[실험 3] 동시성";               run exp3_concurrency
echo "[실험 4] 배치 재처리";          run exp4_batch
echo "[실험 5] 백업과 복원"
mkdir -p backup
t0=$(now); sql "mysqldump -uroot --single-transaction --set-gtid-purged=OFF bank" > backup/bank.sql; t1=$(now)
sql "mysql -uroot -e 'DROP DATABASE IF EXISTS bank_restore; CREATE DATABASE bank_restore'"
t2=$(now); sql "mysql -uroot bank_restore" < backup/bank.sql; t3=$(now)
run exp5_verify_restore $((t1-t0)) $((t3-t2))
echo "[그래프]";                      run charts
