-- Run after 018 as a single fail-fast batch. Keep concurrent legacy writes out until the drop.
USE dev_database;
CREATE TEMPORARY TABLE retire_customer_guard (row_count BIGINT NOT NULL CHECK (row_count = 0));
LOCK TABLES users WRITE, consultations WRITE, messages WRITE, quotes WRITE, accounts READ;
INSERT INTO retire_customer_guard SELECT COUNT(*) FROM users;
INSERT INTO retire_customer_guard SELECT COUNT(*) FROM consultations;
INSERT INTO retire_customer_guard SELECT COUNT(*) FROM messages;
INSERT INTO retire_customer_guard SELECT COUNT(*) FROM quotes;
ALTER TABLE quotes DROP FOREIGN KEY fk_quotes_user,
    ADD CONSTRAINT fk_quotes_account FOREIGN KEY (user_id) REFERENCES accounts (account_id);
DROP TABLE messages, consultations, users;
UNLOCK TABLES;
DROP TEMPORARY TABLE retire_customer_guard;
