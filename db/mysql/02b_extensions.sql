-- =====================================================================
-- CustodyChain — 02b_extensions.sql  (redesign, v2)
-- Three append-only relations added for the investigator workflow.
-- Safe to re-run: CREATE TABLE IF NOT EXISTS; triggers are dropped and
-- re-created by the runner (scripts/setup.py / scripts/migrate.py).
-- =====================================================================
USE custodychain;

-- Unit I/III: 1:1 relationship with evidence (PK = FK). A physical item's
-- integrity rests on its tamper seal — it has NO SHA-256, so the seal number,
-- packaging and condition are recorded instead. BCNF: evidence_id -> all.
CREATE TABLE IF NOT EXISTS physical_seal (
  evidence_id    BIGINT PRIMARY KEY,
  seal_no        VARCHAR(40)  NOT NULL,
  packaging      VARCHAR(120) NOT NULL,
  condition_note VARCHAR(300) NOT NULL,
  recorded_by    INT NOT NULL,
  recorded_at    DATETIME(3) NOT NULL,
  UNIQUE KEY uq_seal_no (seal_no),
  CONSTRAINT fk_ps_ev  FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ps_off FOREIGN KEY (recorded_by) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Receipt acknowledgement of a custody hand-over (0 or 1 per custody record).
-- Only the receiving holder may acknowledge (trigger); seal condition on receipt.
CREATE TABLE IF NOT EXISTS custody_ack (
  custody_id      BIGINT PRIMARY KEY,
  acknowledged_by INT NOT NULL,
  acknowledged_at DATETIME(3) NOT NULL,
  seal_intact     BOOLEAN NOT NULL,
  note            VARCHAR(300) NULL,
  CONSTRAINT fk_ack_cr  FOREIGN KEY (custody_id) REFERENCES custody_record(custody_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ack_off FOREIGN KEY (acknowledged_by) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Every fingerprint / integrity verification actually performed, with its result.
-- The UI only shows "verified" when a PASS row exists here.
CREATE TABLE IF NOT EXISTS integrity_check (
  check_id      BIGINT AUTO_INCREMENT PRIMARY KEY,
  evidence_id   BIGINT NULL,                        -- NULL = whole-system verification
  scope         ENUM('ITEM','SYSTEM') NOT NULL,
  result        ENUM('PASS','FAIL') NOT NULL,
  checks_passed TINYINT NOT NULL,
  checks_total  TINYINT NOT NULL,
  ledger_seq    BIGINT NULL,                         -- ledger head at the time of the check
  detail        VARCHAR(500) NULL,
  checked_by    INT NOT NULL,
  checked_at    DATETIME(3) NOT NULL,
  INDEX ix_ic_ev_at (evidence_id, checked_at),
  CONSTRAINT fk_ic_ev  FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ic_off FOREIGN KEY (checked_by) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ic_counts CHECK (checks_passed BETWEEN 0 AND checks_total),
  CONSTRAINT ck_ic_scope CHECK ((scope = 'SYSTEM') = (evidence_id IS NULL))
) ENGINE=InnoDB;

-- Every backup actually taken (FR34): file names and SHA-256 of the two encrypted
-- dumps (MySQL via mysqldump, MongoDB via a pymongo JSON export). Append-only, so the
-- backup history itself cannot be quietly rewritten.
CREATE TABLE IF NOT EXISTS backup_run (
  backup_id    INT AUTO_INCREMENT PRIMARY KEY,
  trigger_kind ENUM('MANUAL','SCHEDULED') NOT NULL,
  result       ENUM('OK','FAILED') NOT NULL,
  mysql_file   VARCHAR(120) NULL,
  mysql_sha256 CHAR(64) NULL,
  mongo_file   VARCHAR(120) NULL,
  mongo_sha256 CHAR(64) NULL,
  total_bytes  BIGINT NOT NULL DEFAULT 0,
  duration_ms  INT NOT NULL DEFAULT 0,
  detail       VARCHAR(300) NULL,
  started_by   INT NOT NULL,
  started_at   DATETIME(3) NOT NULL,
  CONSTRAINT fk_bk_off FOREIGN KEY (started_by) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT ck_bk_ok CHECK (result = 'FAILED' OR (mysql_sha256 IS NOT NULL AND mongo_sha256 IS NOT NULL)),
  CONSTRAINT ck_bk_sizes CHECK (total_bytes >= 0 AND duration_ms >= 0)
) ENGINE=InnoDB;

DELIMITER $$

-- append-only
CREATE TRIGGER trg_ps_no_update BEFORE UPDATE ON physical_seal FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'physical_seal is append-only; file a correction instead'$$
CREATE TRIGGER trg_ps_no_delete BEFORE DELETE ON physical_seal FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'physical_seal is append-only'$$
CREATE TRIGGER trg_ack_no_update BEFORE UPDATE ON custody_ack FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'custody_ack is append-only'$$
CREATE TRIGGER trg_ack_no_delete BEFORE DELETE ON custody_ack FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'custody_ack is append-only'$$
CREATE TRIGGER trg_ic_no_update BEFORE UPDATE ON integrity_check FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'integrity_check is append-only'$$
CREATE TRIGGER trg_ic_no_delete BEFORE DELETE ON integrity_check FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'integrity_check is append-only'$$

-- business rules
CREATE TRIGGER trg_ps_before_insert BEFORE INSERT ON physical_seal FOR EACH ROW
BEGIN
  IF NOT EXISTS (SELECT 1 FROM evidence WHERE evidence_id = NEW.evidence_id AND kind = 'PHYSICAL') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Seal records apply only to PHYSICAL evidence';
  END IF;
END$$

CREATE TRIGGER trg_ack_before_insert BEFORE INSERT ON custody_ack FOR EACH ROW
BEGIN
  IF NOT EXISTS (SELECT 1 FROM custody_record WHERE custody_id = NEW.custody_id
                 AND holder_officer_id = NEW.acknowledged_by) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only the receiving holder can acknowledge a hand-over';
  END IF;
END$$

-- transactional outbox (same transaction as the change)
CREATE TRIGGER trg_ob_ps_ins AFTER INSERT ON physical_seal FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('physical_seal','INSERT', NEW.evidence_id,
    JSON_OBJECT('evidence_id',NEW.evidence_id,'seal_no',NEW.seal_no,'packaging',NEW.packaging,
      'condition_note',NEW.condition_note,'recorded_by',NEW.recorded_by,'recorded_at',NEW.recorded_at))$$
CREATE TRIGGER trg_ob_ack_ins AFTER INSERT ON custody_ack FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('custody_ack','INSERT', NEW.custody_id,
    JSON_OBJECT('custody_id',NEW.custody_id,'acknowledged_by',NEW.acknowledged_by,
      'acknowledged_at',NEW.acknowledged_at,'seal_intact',NEW.seal_intact,'note',NEW.note))$$
CREATE TRIGGER trg_ob_ic_ins AFTER INSERT ON integrity_check FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('integrity_check','INSERT', NEW.check_id,
    JSON_OBJECT('check_id',NEW.check_id,'evidence_id',NEW.evidence_id,'scope',NEW.scope,'result',NEW.result,
      'checks_passed',NEW.checks_passed,'checks_total',NEW.checks_total,'ledger_seq',NEW.ledger_seq,
      'detail',NEW.detail,'checked_by',NEW.checked_by,'checked_at',NEW.checked_at))$$

CREATE TRIGGER trg_bk_no_update BEFORE UPDATE ON backup_run FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'backup_run is append-only'$$
CREATE TRIGGER trg_bk_no_delete BEFORE DELETE ON backup_run FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'backup_run is append-only'$$

DELIMITER ;
