-- =====================================================================
-- CustodyChain — 06_lab.sql  · DBMS Laboratory objects
-- Everything here runs REAL statements, but only against:
--   * the sandbox investigation LAB-0000 (created by scripts/lab.py), and
--   * lab_access_bench — a SYNTHETIC table used only for index benchmarks.
-- =====================================================================
USE custodychain;

-- Unit II/III: B-tree index demonstration. 200,000 synthetic rows (labelled as such
-- in the UI). Composite index (officer_id, at) also shows the leftmost-prefix rule.
CREATE TABLE IF NOT EXISTS lab_access_bench (
  bench_id   INT AUTO_INCREMENT PRIMARY KEY,
  officer_id INT NOT NULL,
  action     VARCHAR(24) NOT NULL,
  outcome    ENUM('OK','DENIED') NOT NULL,
  at         DATETIME NOT NULL,
  detail     VARCHAR(60) NOT NULL,
  INDEX ix_bench_officer_at (officer_id, at)
) ENGINE=InnoDB;

SET SESSION cte_max_recursion_depth = 250000;

INSERT INTO lab_access_bench(officer_id, action, outcome, at, detail)
WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 200000)
SELECT 1 + (n * 7919) % 500,
       ELT(1 + n % 5, 'VIEW', 'TRANSFER', 'DOWNLOAD', 'VERIFY', 'SEARCH'),
       IF(n % 23 = 0, 'DENIED', 'OK'),
       TIMESTAMP('2026-01-01') + INTERVAL ((n * 37) % 300) DAY + INTERVAL (n % 86400) SECOND,
       CONCAT('synthetic row ', n)
FROM seq
WHERE NOT EXISTS (SELECT 1 FROM lab_access_bench LIMIT 1);

ANALYZE TABLE lab_access_bench;

DELIMITER $$

-- ---------------------------------------------------------------------
-- Module 01 · ACID. One transaction with four real inserts into the real tables
-- (sandbox case only). p_fail_step 1..4 injects a failure at that step:
--   p_fail_kind = 'SIGNAL'     -> a deliberate SIGNAL after the step's insert
--   p_fail_kind = 'CONSTRAINT' -> the step's insert itself violates a real constraint
--       1: UNIQUE malkhana_barcode   2: CHECK released_at >= received_at
--       3: FOREIGN KEY recorded_by   4: ENUM outcome (strict mode)
-- p_fail_step = 5 with SIGNAL fails just before COMMIT.
-- p_hold_ms keeps the transaction open before COMMIT (isolation probe).
-- Any failure -> EXIT HANDLER -> ROLLBACK: nothing from steps 1..n survives.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_lab_acid(IN p_actor_officer_id INT, IN p_fail_step TINYINT, IN p_fail_kind VARCHAR(12),
                             IN p_hold_ms INT)
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_case INT DEFAULT NULL;
  DECLARE v_io INT DEFAULT NULL;
  DECLARE v_unit INT;
  DECLARE v_ev BIGINT;
  DECLARE v_cr BIGINT;
  DECLARE v_now DATETIME(3) DEFAULT NOW(3);
  DECLARE v_dup VARCHAR(32);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;

  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT,ADMIN,AUDITOR');
  SELECT case_id INTO v_case FROM case_file WHERE fir_no = 'LAB-0000' LIMIT 1;
  SELECT officer_id, unit_id INTO v_io, v_unit FROM officer WHERE badge_no = 'LAB-IO-1';
  IF v_case IS NULL OR v_io IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The DBMS Laboratory sandbox is missing. Run: python scripts/lab.py';
  END IF;
  SELECT malkhana_barcode INTO v_dup FROM evidence WHERE malkhana_barcode IS NOT NULL LIMIT 1;

  START TRANSACTION;
  -- step 1: evidence
  INSERT INTO evidence(case_id, kind, evidence_type, title, description, seized_by, seized_at, seizure_place,
                       malkhana_barcode, status)
  VALUES (v_case, 'PHYSICAL', 'usb', 'Lab specimen (ACID demo)',
          'DBMS Laboratory transaction specimen — sandbox record, not real evidence', v_io, v_now,
          'DBMS Laboratory', IF(p_fail_step = 1 AND p_fail_kind = 'CONSTRAINT', v_dup, NULL), 'ACTIVE');
  SET v_ev = LAST_INSERT_ID();
  IF p_fail_step = 1 AND p_fail_kind = 'SIGNAL' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Simulated failure after step 1 (evidence row written)';
  END IF;
  -- step 2: custody record
  INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, released_at, prev_custody_id)
  VALUES (v_ev, v_io, v_unit, 'SEIZURE', v_now,
          IF(p_fail_step = 2 AND p_fail_kind = 'CONSTRAINT', v_now - INTERVAL 1 HOUR, NULL), NULL);
  SET v_cr = LAST_INSERT_ID();
  IF p_fail_step = 2 AND p_fail_kind = 'SIGNAL' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Simulated failure after step 2 (custody record written)';
  END IF;
  -- step 3: seal / integrity metadata (a physical item has no SHA-256)
  INSERT INTO physical_seal(evidence_id, seal_no, packaging, condition_note, recorded_by, recorded_at)
  VALUES (v_ev, CONCAT('LAB-SEAL-', v_ev), 'Anti-static bag, tamper tape', 'Lab specimen',
          IF(p_fail_step = 3 AND p_fail_kind = 'CONSTRAINT', -1, v_io), v_now);
  IF p_fail_step = 3 AND p_fail_kind = 'SIGNAL' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Simulated failure after step 3 (seal metadata written)';
  END IF;
  -- step 4: audit event
  INSERT INTO access_log(officer_id, action, evidence_id, outcome, detail, ip)
  VALUES (p_actor_officer_id, 'LAB_ACID_TXN', v_ev,
          IF(p_fail_step = 4 AND p_fail_kind = 'CONSTRAINT', 'MAYBE', 'OK'), 'DBMS Laboratory transaction', NULL);
  IF p_fail_step = 4 AND p_fail_kind = 'SIGNAL' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Simulated failure after step 4 (audit event written)';
  END IF;
  IF p_hold_ms > 0 THEN
    DO SLEEP(LEAST(p_hold_ms, 5000) / 1000);
  END IF;
  IF p_fail_step = 5 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Simulated failure just before COMMIT';
  END IF;
  COMMIT;
  SELECT v_ev AS evidence_id, v_cr AS custody_id;
END$$

-- Module 04 · Concurrency. Holds the X locks a transfer takes (evidence row, then the open
-- custody row) for p_ms milliseconds, so the lock table and a waiting transfer can be shown.
CREATE PROCEDURE sp_lab_hold_lock(IN p_actor_officer_id INT, IN p_ev BIGINT, IN p_ms INT)
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_x BIGINT;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT,ADMIN,AUDITOR');
  IF NOT EXISTS (SELECT 1 FROM evidence e JOIN case_file c ON c.case_id = e.case_id
                 WHERE e.evidence_id = p_ev AND c.fir_no = 'LAB-0000') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Lab locks may only be taken on sandbox items.';
  END IF;
  START TRANSACTION;
  SELECT evidence_id INTO v_x FROM evidence WHERE evidence_id = p_ev FOR UPDATE;
  SELECT custody_id INTO v_x FROM custody_record WHERE open_evidence_id = p_ev FOR UPDATE;
  DO SLEEP(LEAST(p_ms, 5000) / 1000);
  COMMIT;
END$$

DELIMITER ;
