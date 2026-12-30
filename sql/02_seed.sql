-- 난수 대신 CRC32를 사용해 실행할 때마다 같은 데이터를 만든다
USE bank;
SET SESSION cte_max_recursion_depth = 1000000;

-- 1~4번은 거래가 몰리는 계좌, 나머지는 일반 계좌
INSERT INTO opening_balances (account_id, balance)
WITH RECURSIVE seq (n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 10000)
SELECT n, IF(n <= 4, 1000000000, 5000000) FROM seq;

INSERT INTO accounts (account_id, balance, status)
SELECT account_id, balance, 'ACTIVE' FROM opening_balances;

-- 이체 5건 중 1건은 1~4번 계좌가 보내거나 받는다
INSERT INTO transfers (transfer_id, sender_account_id, receiver_account_id, amount, status, created_at)
WITH RECURSIVE seq (n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 200000),
base AS (
  SELECT n,
         MOD(n, 5) = 0                         AS is_hot,
         1 + MOD(n DIV 5, 4)                   AS hot_id,
         MOD(n DIV 20, 2)                      AS hot_sends,
         5 + MOD(CRC32(CONCAT('s', n)), 9996)  AS a,
         5 + MOD(CRC32(CONCAT('r', n)), 9996)  AS b
  FROM seq
)
SELECT n,
       IF(is_hot AND hot_sends = 1, hot_id, a),
       CASE WHEN is_hot AND hot_sends = 0 THEN hot_id
            WHEN a = b THEN IF(b = 10000, 5, b + 1)
            ELSE b END,
       1000 * (1 + MOD(CRC32(CONCAT('m', n)), 100)),
       'COMPLETED',
       TIMESTAMP('2026-01-01') + INTERVAL n MINUTE
FROM base;

INSERT INTO account_transactions (transfer_id, account_id, direction, amount, created_at)
SELECT t.transfer_id,
       IF(d.direction = 'DEBIT', t.sender_account_id, t.receiver_account_id),
       d.direction, t.amount, t.created_at
FROM transfers t
CROSS JOIN (SELECT 'DEBIT' AS direction UNION ALL SELECT 'CREDIT') d
ORDER BY t.transfer_id, d.direction DESC;

-- 현재 잔액 = 최초 잔액 + 입금 합계 - 출금 합계
UPDATE accounts a
JOIN (
  SELECT account_id, SUM(IF(direction = 'CREDIT', amount, -amount)) AS net
  FROM account_transactions GROUP BY account_id
) l USING (account_id)
SET a.balance = a.balance + l.net;

-- 실험이 끝날 때마다 되돌릴 기준 상태
CREATE TABLE accounts_seed AS SELECT account_id, balance FROM accounts;
ALTER TABLE accounts_seed ADD PRIMARY KEY (account_id);
CREATE TABLE opening_seed AS SELECT account_id, balance FROM opening_balances;
ALTER TABLE opening_seed ADD PRIMARY KEY (account_id);

ANALYZE TABLE accounts, transfers, account_transactions, opening_balances;
