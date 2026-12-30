# 금융 거래 데이터베이스 실험

MySQL 8.4에서 인덱스, 이체 트랜잭션, 잠금 경합, 배치 재처리, 백업 복원, 서버 전환, 시점 복구를 재현하고 개선 전후를 측정한다. 데이터는 모두 가상이다.

## 실행

도커와 파이썬 3이 필요하다. 전체 실행에 10분 정도 걸린다. 디스크 여유가 5GB 이상이면 좋다.

```bash
cp .env.example .env   # 비밀번호를 정해 입력
./run.sh                            # 전체
./run.sh failover pitr charts       # 필요한 단계만
```

- MySQL 접속: `127.0.0.1:3308`, 사용자 `root` (MySQL Workbench로도 접속 가능)
- 컨테이너 정지: `docker compose stop`
- 컨테이너와 데이터 삭제: `docker compose down -v`

## 구성

| 경로 | 내용 |
| --- | --- |
| `docker-compose.yml`, `mysql/`, `runner/` | 실험 환경 |
| `docker-compose.ha.yml` | 실험 6, 7에 쓰는 원본 서버와 복제 서버. 실험이 끝나면 `run.sh`가 지운다 |
| `sql/` | 스키마, 데이터 생성, 정합성 검사, 초기화 |
| `experiments/` | 실험 1~7과 그래프 |
| `results/raw`, `results/charts` | 측정 원본과 그래프 |
