-- =====================================================================
-- CustodyChain — 04_procedures.sql
-- All writes go through these SQL SECURITY DEFINER procedures. Every
-- procedure takes p_actor_officer_id first and checks permission itself,
-- so even a compromised web tier cannot bypass the rules.
-- Unit IV: transactions, row locking (SELECT ... FOR UPDATE), atomicity
--          via EXIT HANDLER + ROLLBACK, dynamic SQL (PREPARE/EXECUTE/USING)
-- Errors are raised with SQLSTATE '45000'; the message tells the user what
-- happened and what to do next.
-- =====================================================================
USE custodychain;

DELIMITER $$

-- ---------- helpers ----------
-- Raises unless the actor exists, is active and has one of the roles (CSV).
CREATE PROCEDURE sp__require(IN p_actor INT, IN p_roles VARCHAR(100))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_role VARCHAR(20) DEFAULT NULL;
  DECLARE v_active BOOLEAN DEFAULT FALSE;
  SELECT role, is_active INTO v_role, v_active FROM officer WHERE officer_id = p_actor;
  IF v_role IS NULL OR NOT v_active THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: your account is not active. Contact the unit administrator.';
  END IF;
  IF FIND_IN_SET(v_role, p_roles) = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: your role is not allowed to perform this action.';
  END IF;
END$$

CREATE FUNCTION fn_can_view_case(p_actor INT, p_case INT) RETURNS BOOLEAN
  READS SQL DATA SQL SECURITY DEFINER
BEGIN
  RETURN EXISTS (SELECT 1 FROM v_case_access WHERE officer_id = p_actor AND case_id = p_case);
END$$

CREATE FUNCTION fn_is_case_member(p_actor INT, p_case INT) RETURNS BOOLEAN
  READS SQL DATA SQL SECURITY DEFINER
BEGIN
  RETURN EXISTS (SELECT 1 FROM case_assignment WHERE officer_id = p_actor AND case_id = p_case)
      OR EXISTS (SELECT 1 FROM case_file WHERE lead_officer_id = p_actor AND case_id = p_case);
END$$

-- ---------- authentication bookkeeping ----------
-- Lockout: 5 consecutive failures lock the account for 15 minutes.
CREATE PROCEDURE sp_record_login(IN p_actor_officer_id INT, IN p_success BOOLEAN)
  SQL SECURITY DEFINER
BEGIN
  IF p_success THEN
    UPDATE officer SET failed_attempts = 0, locked_until = NULL WHERE officer_id = p_actor_officer_id;
  ELSE
    UPDATE officer
       SET failed_attempts = failed_attempts + 1,
           locked_until = IF(failed_attempts + 1 >= 5, NOW(3) + INTERVAL 15 MINUTE, locked_until)
     WHERE officer_id = p_actor_officer_id;
  END IF;
END$$

-- ---------- access log ----------
CREATE PROCEDURE sp_log_access(IN p_actor_officer_id INT, IN p_action VARCHAR(40), IN p_evidence_id BIGINT,
                               IN p_outcome VARCHAR(10), IN p_detail VARCHAR(500), IN p_ip VARCHAR(45))
  SQL SECURITY DEFINER
BEGIN
  INSERT INTO access_log(officer_id, action, evidence_id, outcome, detail, ip)
  VALUES (p_actor_officer_id, p_action,
          IF(EXISTS(SELECT 1 FROM evidence WHERE evidence_id = p_evidence_id), p_evidence_id, NULL),
          p_outcome, LEFT(p_detail, 500), p_ip);
END$$

-- ---------- cases ----------
CREATE PROCEDURE sp_create_case(IN p_actor_officer_id INT, IN p_unit INT, IN p_fir VARCHAR(30),
                                IN p_title VARCHAR(200), IN p_registered DATE, IN p_lead INT,
                                IN p_sections VARCHAR(500), IN p_summary VARCHAR(600))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_case INT;
  DECLARE v_rest VARCHAR(500);
  DECLARE v_code VARCHAR(30);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  CALL sp__require(p_actor_officer_id, 'IO,ADMIN');
  START TRANSACTION;
  IF CHAR_LENGTH(TRIM(COALESCE(p_fir, ''))) < 3 OR CHAR_LENGTH(TRIM(COALESCE(p_title, ''))) < 5 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Enter the FIR number and a title of at least 5 characters.';
  END IF;
  IF p_registered > CURRENT_DATE() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The registration date cannot be in the future.';
  END IF;
  INSERT INTO case_file(unit_id, fir_no, title, summary, status, registered_on, lead_officer_id)
  VALUES (p_unit, TRIM(p_fir), TRIM(p_title), NULLIF(TRIM(p_summary), ''), 'OPEN', p_registered, p_lead);
  SET v_case = LAST_INSERT_ID();
  INSERT INTO case_assignment(case_id, officer_id, role_in_case) VALUES (v_case, p_lead, 'LEAD');
  -- split the CSV of section codes into case_section rows (1NF)
  SET v_rest = TRIM(p_sections);
  WHILE v_rest IS NOT NULL AND v_rest <> '' DO
    SET v_code = TRIM(SUBSTRING_INDEX(v_rest, ',', 1));
    IF v_code <> '' THEN
      INSERT IGNORE INTO case_section(case_id, section_code) VALUES (v_case, v_code);
    END IF;
    SET v_rest = IF(LOCATE(',', v_rest) > 0, SUBSTRING(v_rest, LOCATE(',', v_rest) + 1), '');
  END WHILE;
  COMMIT;
  SELECT v_case AS case_id;
END$$

CREATE PROCEDURE sp_assign_officer(IN p_actor_officer_id INT, IN p_case INT, IN p_officer INT,
                                   IN p_role_in_case VARCHAR(10))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,ADMIN');
  IF NOT EXISTS (SELECT 1 FROM case_file WHERE case_id = p_case
                 AND (lead_officer_id = p_actor_officer_id
                      OR (SELECT role FROM officer WHERE officer_id = p_actor_officer_id) = 'ADMIN')) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: only the lead officer can change the case team.';
  END IF;
  INSERT INTO case_assignment(case_id, officer_id, role_in_case) VALUES (p_case, p_officer, p_role_in_case)
  ON DUPLICATE KEY UPDATE role_in_case = VALUES(role_in_case);
END$$

CREATE PROCEDURE sp_set_case_status(IN p_actor_officer_id INT, IN p_case INT, IN p_status VARCHAR(12))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,ADMIN');
  IF NOT fn_is_case_member(p_actor_officer_id, p_case)
     AND (SELECT role FROM officer WHERE officer_id = p_actor_officer_id) <> 'ADMIN' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you are not on this case team.';
  END IF;
  UPDATE case_file SET status = p_status WHERE case_id = p_case;
END$$

-- ---------- seizure ----------
-- Registers a seized item. A PHYSICAL item gets its first custody record
-- (purpose SEIZURE, holder = seizing officer) in the same transaction.
CREATE PROCEDURE sp_register_seizure(
    IN p_actor_officer_id INT, IN p_case INT, IN p_kind VARCHAR(10), IN p_type VARCHAR(20),
    IN p_description VARCHAR(500), IN p_place VARCHAR(200), IN p_sakshya CHAR(16), IN p_barcode VARCHAR(32),
    IN p_sha256 CHAR(64), IN p_enc_sha256 CHAR(64), IN p_storage_uri VARCHAR(255),
    IN p_file_name VARCHAR(255), IN p_file_size BIGINT, IN p_parent BIGINT)
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_ev BIGINT;
  DECLARE v_now DATETIME(3) DEFAULT NOW(3);
  DECLARE v_unit INT;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  CALL sp__require(p_actor_officer_id, 'IO');
  IF NOT fn_is_case_member(p_actor_officer_id, p_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you are not assigned to this case. Ask the lead officer to add you.';
  END IF;
  IF p_parent IS NOT NULL AND NOT EXISTS (SELECT 1 FROM evidence WHERE evidence_id = p_parent AND case_id = p_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The parent item must belong to the same case.';
  END IF;
  SELECT unit_id INTO v_unit FROM officer WHERE officer_id = p_actor_officer_id;
  START TRANSACTION;
  INSERT INTO evidence(case_id, parent_evidence_id, kind, evidence_type, description, seized_by, seized_at,
                       seizure_place, sakshya_id, malkhana_barcode, sha256, enc_sha256, storage_uri,
                       file_name, file_size, status)
  VALUES (p_case, p_parent, p_kind, p_type, p_description, p_actor_officer_id, v_now, p_place,
          NULLIF(p_sakshya, ''), NULLIF(p_barcode, ''), p_sha256, p_enc_sha256, p_storage_uri,
          p_file_name, p_file_size, 'SEALED_PENDING');
  SET v_ev = LAST_INSERT_ID();
  IF p_kind = 'PHYSICAL' THEN
    INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, prev_custody_id)
    VALUES (v_ev, p_actor_officer_id, v_unit, 'SEIZURE', v_now, NULL);
  END IF;
  COMMIT;
  SELECT v_ev AS evidence_id;
END$$

-- The witness signs as themselves (Flask verifies their password first).
CREATE PROCEDURE sp_add_witness(IN p_actor_officer_id INT, IN p_evidence_id BIGINT)
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,CUSTODIAN,ANALYST,ADMIN');
  IF NOT EXISTS (SELECT 1 FROM evidence WHERE evidence_id = p_evidence_id AND status = 'SEALED_PENDING') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Witness signatures are only taken while the item is SEALED_PENDING.';
  END IF;
  INSERT INTO seizure_witness(evidence_id, officer_id, signed_at) VALUES (p_evidence_id, p_actor_officer_id, NOW(3));
END$$

CREATE PROCEDURE sp_activate_evidence(IN p_actor_officer_id INT, IN p_evidence_id BIGINT)
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO');
  IF NOT EXISTS (SELECT 1 FROM evidence e WHERE e.evidence_id = p_evidence_id
                 AND fn_is_case_member(p_actor_officer_id, e.case_id)) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you are not assigned to this case.';
  END IF;
  UPDATE evidence SET status = 'ACTIVE' WHERE evidence_id = p_evidence_id AND status = 'SEALED_PENDING';
  IF ROW_COUNT() = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only a SEALED_PENDING item can be activated.';
  END IF;
END$$

-- Provenance: a forensic image / extracted file / lab report derived from a parent item.
-- Its hash is recorded at creation and its parent link can never change (frozen column).
CREATE PROCEDURE sp_register_derived(
    IN p_actor_officer_id INT, IN p_parent BIGINT, IN p_type VARCHAR(20), IN p_description VARCHAR(500),
    IN p_sha256 CHAR(64), IN p_enc_sha256 CHAR(64), IN p_storage_uri VARCHAR(255),
    IN p_file_name VARCHAR(255), IN p_file_size BIGINT, IN p_title VARCHAR(120))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_case INT DEFAULT NULL;
  DECLARE v_status VARCHAR(20);
  DECLARE v_place VARCHAR(200);
  CALL sp__require(p_actor_officer_id, 'ANALYST');
  SELECT case_id, status INTO v_case, v_status FROM evidence WHERE evidence_id = p_parent;
  IF v_case IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Parent evidence not found. Check the item number.';
  END IF;
  IF NOT fn_can_view_case(p_actor_officer_id, v_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you have no access to the parent item''s case.';
  END IF;
  IF v_status NOT IN ('ACTIVE','IN_COURT') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The parent item must be ACTIVE (witnessed) before derivatives are registered.';
  END IF;
  IF p_type NOT IN ('forensic_image','extracted_file','document','cctv_export') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Derived items must be a forensic image, extracted file, export or report.';
  END IF;
  SELECT CONCAT('Lab: ', u.unit_name) INTO v_place FROM officer o JOIN unit u ON u.unit_id = o.unit_id
   WHERE o.officer_id = p_actor_officer_id;
  INSERT INTO evidence(case_id, parent_evidence_id, kind, evidence_type, title, description, seized_by, seized_at,
                       seizure_place, sha256, enc_sha256, storage_uri, file_name, file_size, status)
  VALUES (v_case, p_parent, 'DIGITAL', p_type, NULLIF(TRIM(p_title), ''), p_description, p_actor_officer_id, NOW(3),
          v_place, p_sha256, p_enc_sha256, p_storage_uri, p_file_name, p_file_size, 'ACTIVE');
  SELECT LAST_INSERT_ID() AS evidence_id;
END$$

-- Stores the HASH of one Shamir share (never the share itself).
CREATE PROCEDURE sp_add_key_share(IN p_actor_officer_id INT, IN p_evidence_id BIGINT, IN p_index TINYINT,
                                  IN p_holder INT, IN p_share_hash CHAR(64))
  SQL SECURITY DEFINER
BEGIN
  IF NOT EXISTS (SELECT 1 FROM evidence WHERE evidence_id = p_evidence_id AND seized_by = p_actor_officer_id
                 AND kind = 'DIGITAL') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: only the officer who registered the file can issue its key shares.';
  END IF;
  INSERT INTO key_share(evidence_id, share_index, holder_officer_id, share_hash)
  VALUES (p_evidence_id, p_index, p_holder, p_share_hash);
END$$

-- ---------------------------------------------------------------------
-- sp_transfer — hand an item from its current holder to the next one.
-- Unit IV: CONCURRENCY CONTROL WITH ROW LOCKS.
--   Growing phase : the parent evidence row is X-locked first (SELECT ... FOR
--                   UPDATE) — every transfer of the same item serialises here —
--                   then the open custody row.
--   Shrinking     : all locks are released together at COMMIT/ROLLBACK, so
--                   no other transaction ever sees a half-done transfer.
-- Two simultaneous transfers of one item: the second blocks on the first
-- FOR UPDATE, then re-reads the holder, finds it changed, and is refused.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_transfer(IN p_actor_officer_id INT, IN p_ev BIGINT, IN p_from INT, IN p_to INT,
                             IN p_to_unit INT, IN p_purpose VARCHAR(12))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_cur BIGINT DEFAULT NULL;
  DECLARE v_holder INT DEFAULT NULL;
  DECLARE v_status VARCHAR(20) DEFAULT NULL;
  DECLARE v_to_role VARCHAR(20) DEFAULT NULL;
  DECLARE v_to_active BOOLEAN DEFAULT FALSE;
  DECLARE v_now DATETIME(3);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;

  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT');
  IF p_actor_officer_id <> p_from THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only the current holder can transfer';
  END IF;
  SELECT role, is_active INTO v_to_role, v_to_active FROM officer WHERE officer_id = p_to;
  IF v_to_role IS NULL OR NOT v_to_active THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The receiving officer does not exist or is inactive. Pick another receiver.';
  END IF;
  IF p_to = p_from THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'You already hold this item. Pick a different receiver.';
  END IF;
  IF (p_purpose = 'STORAGE' AND v_to_role <> 'CUSTODIAN')
     OR (p_purpose = 'ANALYSIS' AND v_to_role <> 'ANALYST')
     OR (p_purpose = 'COURT' AND v_to_role <> 'COURT')
     OR (p_purpose = 'SEIZURE') THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Receiver role does not match purpose (STORAGE->custodian, ANALYSIS->analyst, COURT->court officer).';
  END IF;

  START TRANSACTION;
  SELECT evidence_id, status INTO p_ev, v_status FROM evidence WHERE evidence_id = p_ev FOR UPDATE;  -- row lock: a second transfer waits here
  IF v_status IS NULL OR v_status NOT IN ('ACTIVE','IN_COURT') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Item must be ACTIVE (witnessed and unsealed) before it can move.';
  END IF;
  SELECT custody_id, holder_officer_id INTO v_cur, v_holder
    FROM custody_record WHERE open_evidence_id = p_ev FOR UPDATE;
  IF v_holder IS NULL OR v_holder <> p_from THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only the current holder can transfer';
  END IF;
  SET v_now = NOW(3);
  UPDATE custody_record SET released_at = v_now WHERE custody_id = v_cur;
  INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, prev_custody_id)
  VALUES (p_ev, p_to, p_to_unit, p_purpose, v_now, v_cur);
  COMMIT;
  SELECT LAST_INSERT_ID() AS custody_id;
END$$

-- ---------- corrections (maker-checker) ----------
CREATE PROCEDURE sp_request_correction(IN p_actor_officer_id INT, IN p_table VARCHAR(20), IN p_target BIGINT,
                                       IN p_field VARCHAR(64), IN p_new_value VARCHAR(500), IN p_reason VARCHAR(500))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_case INT DEFAULT NULL;
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN');
  -- whitelist of correctable fields: the column name comes from this list, never from user text
  IF NOT ((p_table = 'evidence' AND p_field IN ('description','seizure_place','seized_at','sakshya_id','malkhana_barcode'))
       OR (p_table = 'custody_record' AND p_field IN ('received_at','released_at','purpose','unit_id'))
       OR (p_table = 'case_file' AND p_field IN ('title','fir_no','registered_on'))) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This field cannot be corrected. Choose one of the listed fields.';
  END IF;
  IF CHAR_LENGTH(TRIM(COALESCE(p_reason, ''))) < 10 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Give a reason of at least 10 characters for the correction.';
  END IF;
  SET v_case = CASE p_table
    WHEN 'evidence' THEN (SELECT case_id FROM evidence WHERE evidence_id = p_target)
    WHEN 'case_file' THEN (SELECT case_id FROM case_file WHERE case_id = p_target)
    WHEN 'custody_record' THEN (SELECT e.case_id FROM custody_record cr JOIN evidence e
                                ON e.evidence_id = cr.evidence_id WHERE cr.custody_id = p_target) END;
  IF v_case IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The record to correct was not found.';
  END IF;
  IF NOT fn_can_view_case(p_actor_officer_id, v_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you have no access to this case.';
  END IF;
  -- read the current value with a prepared statement; identifiers come from the whitelist above
  SET @corr_old = NULL, @corr_id = p_target;
  SET @corr_sql = CONCAT('SELECT CAST(', p_field, ' AS CHAR) INTO @corr_old FROM ', p_table, ' WHERE ',
                         CASE p_table WHEN 'evidence' THEN 'evidence_id' WHEN 'case_file' THEN 'case_id'
                                      ELSE 'custody_id' END, ' = ?');
  PREPARE st FROM @corr_sql;
  EXECUTE st USING @corr_id;
  DEALLOCATE PREPARE st;
  INSERT INTO correction(target_table, target_id, field_name, old_value, new_value, reason, requested_by, status, created_at)
  VALUES (p_table, p_target, p_field, @corr_old, p_new_value, p_reason, p_actor_officer_id, 'PENDING', NOW(3));
  SELECT LAST_INSERT_ID() AS correction_id;
END$$

CREATE PROCEDURE sp_decide_correction(IN p_actor_officer_id INT, IN p_correction BIGINT, IN p_approve BOOLEAN)
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_req INT DEFAULT NULL;
  DECLARE v_case INT DEFAULT NULL;
  DECLARE v_role VARCHAR(20);
  CALL sp__require(p_actor_officer_id, 'IO,ADMIN');
  SELECT requested_by, case_id INTO v_req, v_case FROM v_corrections
   WHERE correction_id = p_correction AND status = 'PENDING';
  IF v_req IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Correction not found or already decided.';
  END IF;
  IF v_req = p_actor_officer_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'You cannot approve your own correction; another officer must decide it.';
  END IF;
  SELECT role INTO v_role FROM officer WHERE officer_id = p_actor_officer_id;
  IF v_role <> 'ADMIN' AND NOT EXISTS (SELECT 1 FROM case_file WHERE case_id = v_case AND lead_officer_id = p_actor_officer_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: only the lead officer of the case can decide corrections.';
  END IF;
  UPDATE correction SET status = IF(p_approve, 'APPROVED', 'REJECTED'), approved_by = p_actor_officer_id,
         decided_at = NOW(3)
   WHERE correction_id = p_correction;
END$$

-- ---------- court ----------
CREATE PROCEDURE sp_submit_to_court(IN p_actor_officer_id INT, IN p_evidence_id BIGINT, IN p_court_unit INT,
                                    IN p_certificate_sha256 CHAR(64), IN p_ledger_seq BIGINT, IN p_ledger_head CHAR(64))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_case INT DEFAULT NULL;
  DECLARE v_status VARCHAR(20);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  CALL sp__require(p_actor_officer_id, 'IO');
  SELECT case_id, status INTO v_case, v_status FROM evidence WHERE evidence_id = p_evidence_id;
  IF v_case IS NULL OR NOT fn_is_case_member(p_actor_officer_id, v_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you are not assigned to this case.';
  END IF;
  IF v_status NOT IN ('ACTIVE','IN_COURT') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only ACTIVE evidence can be submitted to court.';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM unit WHERE unit_id = p_court_unit AND unit_type = 'court') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Choose a court unit as the destination.';
  END IF;
  START TRANSACTION;
  INSERT INTO court_submission(evidence_id, court_unit_id, submitted_by, submitted_at, certificate_sha256,
                               ledger_seq, ledger_head_hash)
  VALUES (p_evidence_id, p_court_unit, p_actor_officer_id, NOW(3), p_certificate_sha256, p_ledger_seq, p_ledger_head);
  UPDATE evidence SET status = 'IN_COURT' WHERE evidence_id = p_evidence_id AND status <> 'IN_COURT';
  UPDATE case_file SET status = 'UNDER_TRIAL' WHERE case_id = v_case AND status = 'OPEN';
  COMMIT;
  SELECT LAST_INSERT_ID() AS submission_id;
END$$

-- ---------------------------------------------------------------------
-- sp_search_evidence — Unit II/IV: DYNAMIC SQL done safely.
-- The SQL text changes with the filters supplied, but user VALUES are only
-- ever bound through EXECUTE ... USING placeholders. Absent filters keep
-- their placeholder as "? IS NULL" so the USING list is always the same.
-- Column/direction for ORDER BY come from a whitelist, never from input.
-- Returns two result sets: the page of rows, then the total count.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_search_evidence(IN p_actor_officer_id INT, IN p_case INT, IN p_type VARCHAR(20),
                                    IN p_status VARCHAR(20), IN p_from DATE, IN p_to DATE, IN p_keyword VARCHAR(100),
                                    IN p_sort VARCHAR(100), IN p_dir VARCHAR(100), IN p_limit INT, IN p_offset INT,
                                    IN p_holder INT, IN p_integrity VARCHAR(12))
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_where TEXT;
  DECLARE v_order VARCHAR(80);
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT,ADMIN,AUDITOR');
  SET v_where = CONCAT(
    ' WHERE fn_can_view_case(?, v.case_id)',
    IF(p_case IS NULL,   ' AND ? IS NULL', ' AND v.case_id = ?'),
    IF(p_type IS NULL,   ' AND ? IS NULL', ' AND v.evidence_type = ?'),
    IF(p_status IS NULL, ' AND ? IS NULL', ' AND v.status = ?'),
    IF(p_from IS NULL,   ' AND ? IS NULL', ' AND v.seized_at >= ?'),
    IF(p_to IS NULL,     ' AND ? IS NULL', ' AND v.seized_at < (? + INTERVAL 1 DAY)'),
    IF(p_keyword IS NULL OR p_keyword = '', ' AND ? IS NULL',
       ' AND CONCAT_WS(\' \', v.title, v.description, v.case_title, v.fir_no, v.sakshya_id, v.malkhana_barcode, v.sha256, v.file_name) LIKE CONCAT(\'%\', ?, \'%\')'),
    IF(p_holder IS NULL, ' AND ? IS NULL', ' AND v.current_holder_id = ?'),
    IF(p_integrity IS NULL OR p_integrity = '', ' AND ? IS NULL', ' AND v.integrity_status = ?'));
  SET v_order = CONCAT(' ORDER BY ',
    CASE p_sort WHEN 'evidence_id' THEN 'v.evidence_id' WHEN 'status' THEN 'v.status' WHEN 'title' THEN 'v.title'
                WHEN 'type' THEN 'v.evidence_type' WHEN 'case' THEN 'v.fir_no' ELSE 'v.seized_at' END,
    IF(UPPER(p_dir) = 'ASC', ' ASC', ' DESC'), ', v.evidence_id DESC');

  SET @s_actor = p_actor_officer_id, @s_case = p_case, @s_type = p_type, @s_status = p_status,
      @s_from = p_from, @s_to = p_to, @s_kw = NULLIF(p_keyword, ''), @s_holder = p_holder,
      @s_integ = NULLIF(p_integrity, ''),
      @s_limit = LEAST(GREATEST(COALESCE(p_limit, 20), 1), 100), @s_offset = GREATEST(COALESCE(p_offset, 0), 0);

  SET @s_sql = CONCAT('SELECT v.evidence_id, v.case_id, v.item_no, v.fir_no, v.case_title, v.kind, v.evidence_type, ',
                      'v.title, v.description, v.seized_at, v.status, v.sha256, v.current_holder_name, v.current_unit_name, ',
                      'v.parent_evidence_id, v.file_name, v.file_size, v.integrity_status, v.last_check_at, v.sakshya_id, ',
                      'v.current_purpose FROM v_evidence_overview v', v_where, v_order, ' LIMIT ? OFFSET ?');
  PREPARE st FROM @s_sql;
  EXECUTE st USING @s_actor, @s_case, @s_type, @s_status, @s_from, @s_to, @s_kw, @s_holder, @s_integ, @s_limit, @s_offset;
  DEALLOCATE PREPARE st;

  SET @s_sql = CONCAT('SELECT COUNT(*) AS total FROM v_evidence_overview v', v_where);
  PREPARE st FROM @s_sql;
  EXECUTE st USING @s_actor, @s_case, @s_type, @s_status, @s_from, @s_to, @s_kw, @s_holder, @s_integ;
  DEALLOCATE PREPARE st;
END$$

-- ---------- administration ----------
CREATE PROCEDURE sp_create_jurisdiction(IN p_actor_officer_id INT, IN p_state VARCHAR(60), IN p_district VARCHAR(60))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  INSERT INTO jurisdiction(state, district) VALUES (p_state, p_district);
  SELECT LAST_INSERT_ID() AS jurisdiction_id;
END$$

CREATE PROCEDURE sp_create_unit(IN p_actor_officer_id INT, IN p_jurisdiction INT, IN p_name VARCHAR(120),
                                IN p_type VARCHAR(12))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  INSERT INTO unit(jurisdiction_id, unit_name, unit_type) VALUES (p_jurisdiction, p_name, p_type);
  SELECT LAST_INSERT_ID() AS unit_id;
END$$

CREATE PROCEDURE sp_create_officer(IN p_actor_officer_id INT, IN p_badge VARCHAR(20), IN p_name VARCHAR(120),
                                   IN p_designation VARCHAR(80), IN p_role VARCHAR(12), IN p_unit INT,
                                   IN p_password_hash VARCHAR(100))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  INSERT INTO officer(badge_no, full_name, designation, role, unit_id, password_hash)
  VALUES (p_badge, p_name, p_designation, p_role, p_unit, p_password_hash);
  SELECT LAST_INSERT_ID() AS officer_id;
END$$

CREATE PROCEDURE sp_set_officer_active(IN p_actor_officer_id INT, IN p_officer INT, IN p_active BOOLEAN)
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  IF p_officer = p_actor_officer_id AND NOT p_active THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'You cannot deactivate your own account.';
  END IF;
  UPDATE officer SET is_active = p_active, failed_attempts = 0, locked_until = NULL WHERE officer_id = p_officer;
END$$

CREATE PROCEDURE sp_register_vehicle(IN p_actor_officer_id INT, IN p_reg VARCHAR(20), IN p_unit INT,
                                     IN p_key_hash CHAR(64))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  INSERT INTO transport_vehicle(reg_no, unit_id, api_key_hash) VALUES (p_reg, p_unit, p_key_hash);
  SELECT LAST_INSERT_ID() AS vehicle_id;
END$$


-- =====================================================================
-- v2 (redesign) procedures
-- =====================================================================

-- ---------------------------------------------------------------------
-- sp_register_evidence — the guided registration as ONE atomic transaction.
-- Unit IV: either every row below is written, or none is:
--   evidence  ->  custody_record (PHYSICAL)  ->  physical_seal (PHYSICAL)
--   ->  seizure_witness  ->  evidence.status = ACTIVE  ->  key_share x5 (DIGITAL)
-- (+ one ledger_outbox row per insert, written by triggers in the same transaction)
-- p_shares is a JSON array [{"index":1,"holder":7,"hash":"<sha256>"}, ...]; JSON_TABLE
-- turns it into rows (Unit V/II: JSON in a relational engine).
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_register_evidence(
    IN p_actor_officer_id INT, IN p_case INT, IN p_kind VARCHAR(10), IN p_type VARCHAR(20),
    IN p_title VARCHAR(120), IN p_description VARCHAR(500), IN p_place VARCHAR(200), IN p_seized_at DATETIME(3),
    IN p_sakshya CHAR(16), IN p_barcode VARCHAR(32),
    IN p_sha256 CHAR(64), IN p_enc_sha256 CHAR(64), IN p_storage_uri VARCHAR(255),
    IN p_file_name VARCHAR(255), IN p_file_size BIGINT,
    IN p_seal_no VARCHAR(40), IN p_packaging VARCHAR(120), IN p_condition VARCHAR(300),
    IN p_witness INT, IN p_shares JSON)
  SQL SECURITY DEFINER
BEGIN
  DECLARE v_ev BIGINT;
  DECLARE v_unit INT;
  DECLARE v_now DATETIME(3) DEFAULT NOW(3);
  DECLARE v_at DATETIME(3);
  DECLARE v_registered DATE;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;

  CALL sp__require(p_actor_officer_id, 'IO');
  IF NOT fn_is_case_member(p_actor_officer_id, p_case) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you are not assigned to this case. Ask the lead officer to add you.';
  END IF;
  IF CHAR_LENGTH(TRIM(COALESCE(p_title, ''))) < 3 OR CHAR_LENGTH(TRIM(COALESCE(p_description, ''))) < 5
     OR CHAR_LENGTH(TRIM(COALESCE(p_place, ''))) < 3 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Name, description and seizure place are required.';
  END IF;
  SET v_at = COALESCE(p_seized_at, v_now);
  SELECT registered_on INTO v_registered FROM case_file WHERE case_id = p_case;
  IF v_at > v_now + INTERVAL 1 MINUTE THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The seizure time cannot be in the future.';
  END IF;
  IF v_at < v_registered - INTERVAL 30 DAY THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The seizure time is more than 30 days before the FIR was registered.';
  END IF;
  IF p_kind = 'PHYSICAL' AND (CHAR_LENGTH(TRIM(COALESCE(p_seal_no, ''))) < 3 OR CHAR_LENGTH(TRIM(COALESCE(p_packaging, ''))) < 3
                              OR CHAR_LENGTH(TRIM(COALESCE(p_condition, ''))) < 3) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Physical items need a seal number, packaging and condition.';
  END IF;
  IF p_kind = 'DIGITAL' AND (p_shares IS NULL OR JSON_LENGTH(p_shares) <> 5) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A digital file needs exactly five key-share holders.';
  END IF;
  IF p_witness IS NULL OR p_witness = p_actor_officer_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A second officer (not you) must witness the seizure.';
  END IF;
  SELECT unit_id INTO v_unit FROM officer WHERE officer_id = p_actor_officer_id;

  START TRANSACTION;
  INSERT INTO evidence(case_id, parent_evidence_id, kind, evidence_type, title, description, seized_by, seized_at,
                       seizure_place, sakshya_id, malkhana_barcode, sha256, enc_sha256, storage_uri,
                       file_name, file_size, status)
  VALUES (p_case, NULL, p_kind, p_type, TRIM(p_title), TRIM(p_description), p_actor_officer_id, v_at, TRIM(p_place),
          NULLIF(TRIM(p_sakshya), ''), NULLIF(TRIM(p_barcode), ''), p_sha256, p_enc_sha256, p_storage_uri,
          p_file_name, p_file_size, 'SEALED_PENDING');
  SET v_ev = LAST_INSERT_ID();
  IF p_kind = 'PHYSICAL' THEN
    INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at, prev_custody_id)
    VALUES (v_ev, p_actor_officer_id, v_unit, 'SEIZURE', v_at, NULL);
    INSERT INTO physical_seal(evidence_id, seal_no, packaging, condition_note, recorded_by, recorded_at)
    VALUES (v_ev, TRIM(p_seal_no), TRIM(p_packaging), TRIM(p_condition), p_actor_officer_id, v_now);
  ELSE
    INSERT INTO key_share(evidence_id, share_index, holder_officer_id, share_hash)
    SELECT v_ev, j.idx, j.holder, j.hash
    FROM JSON_TABLE(p_shares, '$[*]' COLUMNS (idx TINYINT PATH '$.index', holder INT PATH '$.holder',
                                             hash CHAR(64) PATH '$.hash')) AS j;
  END IF;
  INSERT INTO seizure_witness(evidence_id, officer_id, signed_at) VALUES (v_ev, p_witness, v_now);
  UPDATE evidence SET status = 'ACTIVE' WHERE evidence_id = v_ev;
  COMMIT;
  SELECT v_ev AS evidence_id;
END$$

-- The receiving holder confirms receipt and the seal's condition.
CREATE PROCEDURE sp_acknowledge_custody(IN p_actor_officer_id INT, IN p_custody BIGINT, IN p_seal_intact BOOLEAN,
                                        IN p_note VARCHAR(300))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT');
  IF NOT EXISTS (SELECT 1 FROM custody_record WHERE custody_id = p_custody AND prev_custody_id IS NOT NULL) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'There is no hand-over to acknowledge for that record.';
  END IF;
  IF EXISTS (SELECT 1 FROM custody_ack WHERE custody_id = p_custody) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This hand-over has already been acknowledged.';
  END IF;
  INSERT INTO custody_ack(custody_id, acknowledged_by, acknowledged_at, seal_intact, note)
  VALUES (p_custody, p_actor_officer_id, NOW(3), p_seal_intact, NULLIF(TRIM(p_note), ''));
END$$

-- Records a verification that the backend actually performed (append-only).
CREATE PROCEDURE sp_record_integrity_check(IN p_actor_officer_id INT, IN p_evidence_id BIGINT, IN p_result VARCHAR(4),
                                           IN p_passed TINYINT, IN p_total TINYINT, IN p_seq BIGINT,
                                           IN p_detail VARCHAR(500))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT,ADMIN,AUDITOR');
  IF p_evidence_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM evidence e WHERE e.evidence_id = p_evidence_id
                                               AND fn_can_view_case(p_actor_officer_id, e.case_id)) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Permission denied: you have no access to this item.';
  END IF;
  INSERT INTO integrity_check(evidence_id, scope, result, checks_passed, checks_total, ledger_seq, detail,
                              checked_by, checked_at)
  VALUES (p_evidence_id, IF(p_evidence_id IS NULL, 'SYSTEM', 'ITEM'), p_result, p_passed, p_total, p_seq,
          LEFT(p_detail, 500), p_actor_officer_id, NOW(3));
  SELECT LAST_INSERT_ID() AS check_id;
END$$


-- ---------- passwords (FR3) ----------
-- An officer changes their own password (Flask verifies the current one with bcrypt first).
CREATE PROCEDURE sp_change_password(IN p_actor_officer_id INT, IN p_password_hash VARCHAR(100))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'IO,ANALYST,CUSTODIAN,COURT,ADMIN,AUDITOR');
  IF p_password_hash NOT LIKE '$2%' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only bcrypt password hashes can be stored.';
  END IF;
  UPDATE officer SET password_hash = p_password_hash, failed_attempts = 0, locked_until = NULL
   WHERE officer_id = p_actor_officer_id;
END$$

-- An administrator resets another officer's password and unlocks the account.
CREATE PROCEDURE sp_reset_password(IN p_actor_officer_id INT, IN p_officer INT, IN p_password_hash VARCHAR(100))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, 'ADMIN');
  IF p_officer = p_actor_officer_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Use your profile page to change your own password.';
  END IF;
  IF p_password_hash NOT LIKE '$2%' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only bcrypt password hashes can be stored.';
  END IF;
  UPDATE officer SET password_hash = p_password_hash, failed_attempts = 0, locked_until = NULL
   WHERE officer_id = p_officer;
  IF ROW_COUNT() = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'That officer does not exist.';
  END IF;
END$$


-- ---------- backups (FR34) ----------
-- Records one backup run. ADMIN for "Run now"; the nightly scheduler uses the
-- system account SYS-SCHEDULER (role AUDITOR — least privilege, it cannot change data).
CREATE PROCEDURE sp_record_backup(IN p_actor_officer_id INT, IN p_kind VARCHAR(10), IN p_result VARCHAR(6),
                                  IN p_mysql_file VARCHAR(120), IN p_mysql_sha CHAR(64),
                                  IN p_mongo_file VARCHAR(120), IN p_mongo_sha CHAR(64),
                                  IN p_bytes BIGINT, IN p_ms INT, IN p_detail VARCHAR(300))
  SQL SECURITY DEFINER
BEGIN
  CALL sp__require(p_actor_officer_id, IF(p_kind = 'SCHEDULED', 'AUDITOR,ADMIN', 'ADMIN'));
  INSERT INTO backup_run(trigger_kind, result, mysql_file, mysql_sha256, mongo_file, mongo_sha256, total_bytes,
                         duration_ms, detail, started_by, started_at)
  VALUES (p_kind, p_result, p_mysql_file, p_mysql_sha, p_mongo_file, p_mongo_sha, COALESCE(p_bytes, 0),
          COALESCE(p_ms, 0), LEFT(p_detail, 300), p_actor_officer_id, NOW(3));
  SELECT LAST_INSERT_ID() AS backup_id;
END$$

DELIMITER ;
