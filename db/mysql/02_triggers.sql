-- =====================================================================
-- CustodyChain — 02_triggers.sql
-- Unit II/IV: triggers as active integrity constraints.
--   (a) append-only tables: history is never edited or deleted
--   (b) frozen columns: identity and hash columns of evidence never change
--   (c) business rules a CHECK cannot express (they need other rows)
--   (d) transactional outbox: every committed change is copied, in the SAME
--       transaction, into ledger_outbox (atomic with the change itself)
-- `<=>` is the NULL-safe equality operator (NULL <=> NULL is TRUE).
-- =====================================================================
USE custodychain;

DELIMITER $$

-- ---------------------------------------------------------------------
-- (a) custody_record: append-only. The only legal UPDATE is closing the
--     open record (released_at NULL -> value) with every other column unchanged.
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_cr_before_insert BEFORE INSERT ON custody_record FOR EACH ROW
BEGIN
  DECLARE v_kind VARCHAR(10);
  SELECT kind INTO v_kind FROM evidence WHERE evidence_id = NEW.evidence_id;
  IF v_kind <> 'PHYSICAL' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Custody records apply only to PHYSICAL evidence';
  END IF;
END$$

CREATE TRIGGER trg_cr_before_update BEFORE UPDATE ON custody_record FOR EACH ROW
BEGIN
  IF NOT (OLD.released_at IS NULL AND NEW.released_at IS NOT NULL
          AND NEW.custody_id        <=> OLD.custody_id
          AND NEW.evidence_id       <=> OLD.evidence_id
          AND NEW.holder_officer_id <=> OLD.holder_officer_id
          AND NEW.unit_id           <=> OLD.unit_id
          AND NEW.purpose           <=> OLD.purpose
          AND NEW.received_at       <=> OLD.received_at
          AND NEW.prev_custody_id   <=> OLD.prev_custody_id) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'custody_record is append-only: only closing an open record is allowed; file a correction instead';
  END IF;
END$$

CREATE TRIGGER trg_cr_before_delete BEFORE DELETE ON custody_record FOR EACH ROW
BEGIN
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'custody_record is append-only: rows can never be deleted';
END$$

-- ---------------------------------------------------------------------
-- (a) Fully append-only tables: no UPDATE, no DELETE
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_sw_no_update BEFORE UPDATE ON seizure_witness FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'seizure_witness is append-only'$$
CREATE TRIGGER trg_sw_no_delete BEFORE DELETE ON seizure_witness FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'seizure_witness is append-only'$$
CREATE TRIGGER trg_ks_no_update BEFORE UPDATE ON key_share FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'key_share is append-only'$$
CREATE TRIGGER trg_ks_no_delete BEFORE DELETE ON key_share FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'key_share is append-only'$$
CREATE TRIGGER trg_al_no_update BEFORE UPDATE ON access_log FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'access_log is append-only'$$
CREATE TRIGGER trg_al_no_delete BEFORE DELETE ON access_log FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'access_log is append-only'$$
CREATE TRIGGER trg_cs_no_update BEFORE UPDATE ON court_submission FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'court_submission is append-only'$$
CREATE TRIGGER trg_cs_no_delete BEFORE DELETE ON court_submission FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'court_submission is append-only'$$

-- (c) A witness must be a different officer from the one who seized the item
CREATE TRIGGER trg_sw_before_insert BEFORE INSERT ON seizure_witness FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM evidence WHERE evidence_id = NEW.evidence_id AND seized_by = NEW.officer_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'The seizing officer cannot witness their own seizure';
  END IF;
END$$

-- ---------------------------------------------------------------------
-- (b) evidence: only `status` may change; identity/hash columns are frozen.
-- (c) SEALED_PENDING -> ACTIVE needs at least one distinct witness.
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_ev_before_update BEFORE UPDATE ON evidence FOR EACH ROW
BEGIN
  IF NOT (NEW.evidence_id        <=> OLD.evidence_id
      AND NEW.case_id            <=> OLD.case_id
      AND NEW.item_no            <=> OLD.item_no
      AND NEW.parent_evidence_id <=> OLD.parent_evidence_id
      AND NEW.kind               <=> OLD.kind
      AND NEW.evidence_type      <=> OLD.evidence_type
      AND NEW.title              <=> OLD.title
      AND NEW.description        <=> OLD.description
      AND NEW.seized_by          <=> OLD.seized_by
      AND NEW.seized_at          <=> OLD.seized_at
      AND NEW.seizure_place      <=> OLD.seizure_place
      AND NEW.sakshya_id         <=> OLD.sakshya_id
      AND NEW.malkhana_barcode   <=> OLD.malkhana_barcode
      AND NEW.sha256             <=> OLD.sha256
      AND NEW.enc_sha256         <=> OLD.enc_sha256
      AND NEW.storage_uri        <=> OLD.storage_uri
      AND NEW.file_name          <=> OLD.file_name
      AND NEW.file_size          <=> OLD.file_size) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'evidence identity and hash columns are frozen; only status may change';
  END IF;
  IF OLD.status = 'SEALED_PENDING' AND NEW.status = 'ACTIVE'
     AND NOT EXISTS (SELECT 1 FROM seizure_witness w
                     WHERE w.evidence_id = NEW.evidence_id AND w.officer_id <> NEW.seized_by) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Evidence cannot be activated without a witness signature';
  END IF;
  IF OLD.status = 'DISPOSED' AND NEW.status <> 'DISPOSED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Disposed evidence cannot change status';
  END IF;
END$$

-- (b2) item numbers inside an FIR: 1, 2, 3 … The case row is locked first (SELECT … FOR UPDATE)
--      so two officers registering into the same FIR at once are serialised (row lock) and can
--      never compute the same MAX(item_no)+1; UNIQUE(case_id, item_no) is the safety net.
CREATE TRIGGER trg_ev_item_no BEFORE INSERT ON evidence FOR EACH ROW
BEGIN
  DECLARE v_case INT;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_case = NULL;
  SELECT case_id INTO v_case FROM case_file WHERE case_id = NEW.case_id FOR UPDATE;
  SET NEW.item_no = (SELECT COALESCE(MAX(item_no), 0) + 1 FROM evidence WHERE case_id = NEW.case_id);
END$$

CREATE TRIGGER trg_ev_before_delete BEFORE DELETE ON evidence FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'evidence rows can never be deleted'$$

-- correction: only PENDING -> APPROVED/REJECTED, setting approved_by + decided_at
CREATE TRIGGER trg_corr_before_update BEFORE UPDATE ON correction FOR EACH ROW
BEGIN
  IF NOT (OLD.status = 'PENDING' AND NEW.status IN ('APPROVED','REJECTED')
          AND NEW.approved_by IS NOT NULL AND NEW.decided_at IS NOT NULL
          AND OLD.approved_by IS NULL AND OLD.decided_at IS NULL
          AND NEW.correction_id <=> OLD.correction_id
          AND NEW.target_table  <=> OLD.target_table
          AND NEW.target_id     <=> OLD.target_id
          AND NEW.field_name    <=> OLD.field_name
          AND NEW.old_value     <=> OLD.old_value
          AND NEW.new_value     <=> OLD.new_value
          AND NEW.reason        <=> OLD.reason
          AND NEW.requested_by  <=> OLD.requested_by
          AND NEW.created_at    <=> OLD.created_at) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A correction can only be decided once (PENDING -> APPROVED/REJECTED)';
  END IF;
END$$
CREATE TRIGGER trg_corr_before_delete BEFORE DELETE ON correction FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'correction is append-only'$$

-- ledger_outbox: only shipped_at NULL -> value
CREATE TRIGGER trg_ob_before_update BEFORE UPDATE ON ledger_outbox FOR EACH ROW
BEGIN
  IF NOT (OLD.shipped_at IS NULL AND NEW.shipped_at IS NOT NULL
          AND NEW.outbox_id <=> OLD.outbox_id AND NEW.table_name <=> OLD.table_name
          AND NEW.op <=> OLD.op AND NEW.pk_value <=> OLD.pk_value
          AND NEW.row_json <=> OLD.row_json AND NEW.created_at <=> OLD.created_at) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ledger_outbox rows are immutable except shipped_at';
  END IF;
END$$
CREATE TRIGGER trg_ob_before_delete BEFORE DELETE ON ledger_outbox FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ledger_outbox is append-only'$$

-- ---------------------------------------------------------------------
-- (d) Transactional outbox triggers (AFTER INSERT / AFTER UPDATE).
-- Because the trigger runs inside the caller's transaction, either both the
-- business row and its outbox entry commit, or neither does.
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_ob_case_ins AFTER INSERT ON case_file FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('case_file','INSERT', NEW.case_id,
    JSON_OBJECT('case_id',NEW.case_id,'unit_id',NEW.unit_id,'fir_no',NEW.fir_no,'title',NEW.title,'summary',NEW.summary,
                'status',NEW.status,'registered_on',NEW.registered_on,'lead_officer_id',NEW.lead_officer_id))$$
CREATE TRIGGER trg_ob_case_upd AFTER UPDATE ON case_file FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('case_file','UPDATE', NEW.case_id,
    JSON_OBJECT('case_id',NEW.case_id,'unit_id',NEW.unit_id,'fir_no',NEW.fir_no,'title',NEW.title,'summary',NEW.summary,
                'status',NEW.status,'registered_on',NEW.registered_on,'lead_officer_id',NEW.lead_officer_id))$$

CREATE TRIGGER trg_ob_ev_ins AFTER INSERT ON evidence FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('evidence','INSERT', NEW.evidence_id,
    JSON_OBJECT('evidence_id',NEW.evidence_id,'case_id',NEW.case_id,'item_no',NEW.item_no,'parent_evidence_id',NEW.parent_evidence_id,
      'kind',NEW.kind,'evidence_type',NEW.evidence_type,'title',NEW.title,'description',NEW.description,'seized_by',NEW.seized_by,
      'seized_at',NEW.seized_at,'seizure_place',NEW.seizure_place,'sakshya_id',NEW.sakshya_id,
      'malkhana_barcode',NEW.malkhana_barcode,'sha256',NEW.sha256,'enc_sha256',NEW.enc_sha256,
      'storage_uri',NEW.storage_uri,'file_name',NEW.file_name,'file_size',NEW.file_size,'status',NEW.status))$$
CREATE TRIGGER trg_ob_ev_upd AFTER UPDATE ON evidence FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('evidence','UPDATE', NEW.evidence_id,
    JSON_OBJECT('evidence_id',NEW.evidence_id,'case_id',NEW.case_id,'item_no',NEW.item_no,'parent_evidence_id',NEW.parent_evidence_id,
      'kind',NEW.kind,'evidence_type',NEW.evidence_type,'title',NEW.title,'description',NEW.description,'seized_by',NEW.seized_by,
      'seized_at',NEW.seized_at,'seizure_place',NEW.seizure_place,'sakshya_id',NEW.sakshya_id,
      'malkhana_barcode',NEW.malkhana_barcode,'sha256',NEW.sha256,'enc_sha256',NEW.enc_sha256,
      'storage_uri',NEW.storage_uri,'file_name',NEW.file_name,'file_size',NEW.file_size,'status',NEW.status))$$

CREATE TRIGGER trg_ob_cr_ins AFTER INSERT ON custody_record FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('custody_record','INSERT', NEW.custody_id,
    JSON_OBJECT('custody_id',NEW.custody_id,'evidence_id',NEW.evidence_id,'holder_officer_id',NEW.holder_officer_id,
      'unit_id',NEW.unit_id,'purpose',NEW.purpose,'received_at',NEW.received_at,'released_at',NEW.released_at,
      'prev_custody_id',NEW.prev_custody_id))$$
CREATE TRIGGER trg_ob_cr_upd AFTER UPDATE ON custody_record FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('custody_record','UPDATE', NEW.custody_id,
    JSON_OBJECT('custody_id',NEW.custody_id,'evidence_id',NEW.evidence_id,'holder_officer_id',NEW.holder_officer_id,
      'unit_id',NEW.unit_id,'purpose',NEW.purpose,'received_at',NEW.received_at,'released_at',NEW.released_at,
      'prev_custody_id',NEW.prev_custody_id))$$

CREATE TRIGGER trg_ob_sw_ins AFTER INSERT ON seizure_witness FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('seizure_witness','INSERT',
    CONCAT(NEW.evidence_id,':',NEW.officer_id),
    JSON_OBJECT('evidence_id',NEW.evidence_id,'officer_id',NEW.officer_id,'signed_at',NEW.signed_at))$$

CREATE TRIGGER trg_ob_corr_ins AFTER INSERT ON correction FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('correction','INSERT', NEW.correction_id,
    JSON_OBJECT('correction_id',NEW.correction_id,'target_table',NEW.target_table,'target_id',NEW.target_id,
      'field_name',NEW.field_name,'old_value',NEW.old_value,'new_value',NEW.new_value,'reason',NEW.reason,
      'requested_by',NEW.requested_by,'approved_by',NEW.approved_by,'status',NEW.status,
      'created_at',NEW.created_at,'decided_at',NEW.decided_at))$$
CREATE TRIGGER trg_ob_corr_upd AFTER UPDATE ON correction FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('correction','UPDATE', NEW.correction_id,
    JSON_OBJECT('correction_id',NEW.correction_id,'target_table',NEW.target_table,'target_id',NEW.target_id,
      'field_name',NEW.field_name,'old_value',NEW.old_value,'new_value',NEW.new_value,'reason',NEW.reason,
      'requested_by',NEW.requested_by,'approved_by',NEW.approved_by,'status',NEW.status,
      'created_at',NEW.created_at,'decided_at',NEW.decided_at))$$

CREATE TRIGGER trg_ob_cs_ins AFTER INSERT ON court_submission FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('court_submission','INSERT', NEW.submission_id,
    JSON_OBJECT('submission_id',NEW.submission_id,'evidence_id',NEW.evidence_id,'court_unit_id',NEW.court_unit_id,
      'submitted_by',NEW.submitted_by,'submitted_at',NEW.submitted_at,'certificate_sha256',NEW.certificate_sha256,
      'ledger_seq',NEW.ledger_seq,'ledger_head_hash',NEW.ledger_head_hash))$$

CREATE TRIGGER trg_ob_ks_ins AFTER INSERT ON key_share FOR EACH ROW
  INSERT INTO ledger_outbox(table_name, op, pk_value, row_json) VALUES ('key_share','INSERT',
    CONCAT(NEW.evidence_id,':',NEW.share_index),
    JSON_OBJECT('evidence_id',NEW.evidence_id,'share_index',NEW.share_index,
      'holder_officer_id',NEW.holder_officer_id,'share_hash',NEW.share_hash))$$

DELIMITER ;
