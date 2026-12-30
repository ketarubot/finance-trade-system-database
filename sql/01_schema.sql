-- 핵심 테이블 3개와 실험 보조 테이블
DROP DATABASE IF EXISTS bank;
CREATE DATABASE bank;
USE bank;

CREATE TABLE accounts (
  account_id INT           NOT NULL PRIMARY KEY,
  balance    DECIMAL(15,2) NOT NULL,
  status     VARCHAR(10)   NOT NULL DEFAULT 'ACTIVE',
  CONSTRAINT ck_balance CHECK (balance >= 0)
);

CREATE TABLE transfers (
  transfer_id         BIGINT        NOT NULL AUTO_INCREMENT PRIMARY KEY,
  request_key         VARCHAR(64)   NULL,
  sender_account_id   INT           NOT NULL,
  receiver_account_id INT           NOT NULL,
  amount              DECIMAL(15,2) NOT NULL,
  status              VARCHAR(10)   NOT NULL,
  created_at          DATETIME(6)   NOT NULL,
  UNIQUE KEY uk_request_key (request_key),
  CONSTRAINT ck_amount   CHECK (amount > 0),
  CONSTRAINT fk_sender   FOREIGN KEY (sender_account_id)   REFERENCES accounts (account_id),
  CONSTRAINT fk_receiver FOREIGN KEY (receiver_account_id) REFERENCES accounts (account_id)
);

CREATE TABLE account_transactions (
  entry_id    BIGINT                  NOT NULL AUTO_INCREMENT PRIMARY KEY,
  transfer_id BIGINT                  NOT NULL,
  account_id  INT                     NOT NULL,
  direction   ENUM('DEBIT','CREDIT')  NOT NULL,
  amount      DECIMAL(15,2)           NOT NULL,
  created_at  DATETIME(6)             NOT NULL,
  UNIQUE KEY uk_transfer_direction (transfer_id, direction),
  KEY idx_account_created (account_id, created_at),
  CONSTRAINT ck_entry_amount CHECK (amount > 0),
  CONSTRAINT fk_transfer FOREIGN KEY (transfer_id) REFERENCES transfers (transfer_id),
  CONSTRAINT fk_account  FOREIGN KEY (account_id)  REFERENCES accounts (account_id)
);

-- 정합성 검사 기준이 되는 최초 잔액
CREATE TABLE opening_balances (
  account_id INT           NOT NULL PRIMARY KEY,
  balance    DECIMAL(15,2) NOT NULL
);

-- 롤백된 이체의 실패 사유. 없는 계좌 번호도 남겨야 하므로 외래 키를 두지 않는다
CREATE TABLE transfer_failures (
  failure_id          BIGINT        NOT NULL AUTO_INCREMENT PRIMARY KEY,
  sender_account_id   INT           NOT NULL,
  receiver_account_id INT           NOT NULL,
  amount              DECIMAL(15,2) NOT NULL,
  reason              VARCHAR(100)  NOT NULL,
  created_at          DATETIME(6)   NOT NULL
);

-- 배치 실험용: 처리할 이체 목록과 진행 지점
CREATE TABLE batch_items (
  item_id             INT           NOT NULL PRIMARY KEY,
  request_key         VARCHAR(64)   NOT NULL UNIQUE,
  sender_account_id   INT           NOT NULL,
  receiver_account_id INT           NOT NULL,
  amount              DECIMAL(15,2) NOT NULL
);

CREATE TABLE batch_jobs (
  job_id       INT         NOT NULL PRIMARY KEY,
  total_items  INT         NOT NULL,
  last_item_id INT         NOT NULL DEFAULT 0,
  status       VARCHAR(10) NOT NULL,
  updated_at   DATETIME(6) NOT NULL
);
