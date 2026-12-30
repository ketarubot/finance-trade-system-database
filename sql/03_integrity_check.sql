-- 모든 값이 0이어야 정상
SELECT
  (SELECT COUNT(*) FROM accounts WHERE balance < 0) AS negative_balance,

  (SELECT SUM(balance) FROM accounts) - (SELECT SUM(balance) FROM opening_balances) AS total_diff,

  -- 완료된 이체마다 출금 1건과 입금 1건이 계좌·금액까지 맞게 있는가
  (SELECT COUNT(*) FROM (
     SELECT t.transfer_id
     FROM transfers t LEFT JOIN account_transactions e ON e.transfer_id = t.transfer_id
     WHERE t.status = 'COMPLETED'
     GROUP BY t.transfer_id
     HAVING COUNT(e.entry_id) <> 2
        OR SUM(e.direction = 'DEBIT'  AND e.account_id = t.sender_account_id   AND e.amount = t.amount) <> 1
        OR SUM(e.direction = 'CREDIT' AND e.account_id = t.receiver_account_id AND e.amount = t.amount) <> 1
  ) x) AS broken_transfers,

  (SELECT COUNT(*) FROM account_transactions e
     LEFT JOIN transfers t ON t.transfer_id = e.transfer_id AND t.status = 'COMPLETED'
     WHERE t.transfer_id IS NULL) AS orphan_entries,

  -- 잔액이 거래 내역으로 설명되지 않는 계좌
  (SELECT COUNT(*) FROM accounts a
     JOIN opening_balances o USING (account_id)
     LEFT JOIN (SELECT account_id, SUM(IF(direction = 'CREDIT', amount, -amount)) AS net
                FROM account_transactions GROUP BY account_id) l USING (account_id)
     WHERE a.balance <> o.balance + COALESCE(l.net, 0)) AS balance_mismatch;
