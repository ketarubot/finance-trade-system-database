-- 실험 중 추가된 데이터만 지우고 기준 상태로 되돌린다
DELETE FROM account_transactions WHERE transfer_id > 200000;
DELETE FROM transfers WHERE transfer_id > 200000;
DELETE FROM transfer_failures;
DELETE FROM batch_jobs;
UPDATE accounts a JOIN accounts_seed s USING (account_id) SET a.balance = s.balance WHERE a.balance <> s.balance;
UPDATE opening_balances o JOIN opening_seed s USING (account_id) SET o.balance = s.balance WHERE o.balance <> s.balance;
