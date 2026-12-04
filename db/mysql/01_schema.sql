-- =====================================================================
-- CustodyChain — 01_schema.sql
-- Tamper-evident chain-of-custody for digital evidence (MySQL 8.0, InnoDB)
--
-- Every table is in BCNF (proofs: docs/normalization.md).
-- Unit I  : ER -> relational mapping (strong/weak entities, 1:N, M:N, recursive)
-- Unit II : keys, integrity constraints (PK, FK, UNIQUE, CHECK, NOT NULL)
-- Unit III: normalization (1NF fixes via case_section / case_assignment)
-- =====================================================================
DROP DATABASE IF EXISTS custodychain;
CREATE DATABASE custodychain CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE custodychain;

-- Unit II: strong entity with a composite candidate key (state, district)
CREATE TABLE jurisdiction (
  jurisdiction_id INT AUTO_INCREMENT PRIMARY KEY,
  state           VARCHAR(60) NOT NULL,
  district        VARCHAR(60) NOT NULL,
  UNIQUE KEY uq_juris (state, district)
) ENGINE=InnoDB;

-- Unit I: 1:N relationship jurisdiction -> unit (total participation of unit)
CREATE TABLE unit (
  unit_id         INT AUTO_INCREMENT PRIMARY KEY,
  jurisdiction_id INT NOT NULL,
  unit_name       VARCHAR(120) NOT NULL,
  unit_type       ENUM('station','cyber_cell','malkhana','fsl','court') NOT NULL,
  UNIQUE KEY uq_unit_name (jurisdiction_id, unit_name),
  CONSTRAINT fk_unit_juris FOREIGN KEY (jurisdiction_id)
    REFERENCES jurisdiction(jurisdiction_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Unit II: badge_no is a second candidate key (UNIQUE NOT NULL)
CREATE TABLE officer (
  officer_id      INT AUTO_INCREMENT PRIMARY KEY,
  badge_no        VARCHAR(20) NOT NULL UNIQUE,
  full_name       VARCHAR(120) NOT NULL,
  designation     VARCHAR(80)  NOT NULL,
  role            ENUM('IO','ANALYST','CUSTODIAN','COURT','ADMIN','AUDITOR') NOT NULL,
  unit_id         INT NOT NULL,
  password_hash   VARCHAR(100) NOT NULL,           -- bcrypt, never plaintext
  failed_attempts INT NOT NULL DEFAULT 0,
  locked_until    DATETIME(3) NULL,
  is_active       BOOLEAN NOT NULL DEFAULT TRUE,
  created_at      DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  CONSTRAINT fk_officer_unit FOREIGN KEY (unit_id) REFERENCES unit(unit_id) ON DELETE RESTRICT,
  CONSTRAINT ck_failed CHECK (failed_attempts >= 0)
) ENGINE=InnoDB;

CREATE TABLE legal_section (
  section_code VARCHAR(30) PRIMARY KEY,           -- e.g. 'IT_ACT-66C'
  act          ENUM('BNS','BNSS','BSA','IT_ACT') NOT NULL,
  title        VARCHAR(200) NOT NULL
) ENGINE=InnoDB;

-- Unit II: (unit_id, fir_no) is a second candidate key — FIR numbers restart per station
CREATE TABLE case_file (
  case_id         INT AUTO_INCREMENT PRIMARY KEY,
  unit_id         INT NOT NULL,
  fir_no          VARCHAR(30) NOT NULL,
  title           VARCHAR(200) NOT NULL,
  summary         VARCHAR(600) NULL,              -- investigation description shown on the dossier
  status          ENUM('OPEN','UNDER_TRIAL','CLOSED') NOT NULL DEFAULT 'OPEN',
  registered_on   DATE NOT NULL,
  lead_officer_id INT NOT NULL,
  UNIQUE KEY uq_case_fir (unit_id, fir_no),
  CONSTRAINT fk_case_unit FOREIGN KEY (unit_id) REFERENCES unit(unit_id) ON DELETE RESTRICT,
  CONSTRAINT fk_case_lead FOREIGN KEY (lead_officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Unit III: 1NF — the paper register's multivalued "Sections of law" column
-- becomes its own relation (M:N between case_file and legal_section).
CREATE TABLE case_section (
  case_id      INT NOT NULL,
  section_code VARCHAR(30) NOT NULL,
  PRIMARY KEY (case_id, section_code),
  CONSTRAINT fk_cs_case FOREIGN KEY (case_id) REFERENCES case_file(case_id) ON DELETE RESTRICT,
  CONSTRAINT fk_cs_sec  FOREIGN KEY (section_code) REFERENCES legal_section(section_code) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Unit I: M:N relationship with an attribute (role_in_case)
CREATE TABLE case_assignment (
  case_id      INT NOT NULL,
  officer_id   INT NOT NULL,
  role_in_case ENUM('LEAD','MEMBER','ANALYST') NOT NULL,
  PRIMARY KEY (case_id, officer_id),
  CONSTRAINT fk_ca_case FOREIGN KEY (case_id) REFERENCES case_file(case_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ca_off  FOREIGN KEY (officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Unit I: recursive (unary) relationship parent_evidence_id -> evidence (provenance)
-- Unit II: CHECK constraint — a DIGITAL item must carry its hashes and storage location
CREATE TABLE evidence (
  evidence_id        BIGINT AUTO_INCREMENT PRIMARY KEY,
  case_id            INT NOT NULL,
  item_no            INT NOT NULL DEFAULT 0,      -- item number within the FIR (1, 2, 3 …), set by trigger
  parent_evidence_id BIGINT NULL,
  kind               ENUM('PHYSICAL','DIGITAL') NOT NULL,
  evidence_type      ENUM('phone','laptop','hdd','usb','sim','forensic_image','extracted_file',
                          'cctv_export','document') NOT NULL,
  title              VARCHAR(120) NULL,           -- short evidence name (older rows may be NULL)
  description        VARCHAR(500) NOT NULL,
  seized_by          INT NOT NULL,
  seized_at          DATETIME(3) NOT NULL,
  seizure_place      VARCHAR(200) NOT NULL,
  sakshya_id         CHAR(16) NULL UNIQUE,        -- eSakshya capture id (scene recording)
  malkhana_barcode   VARCHAR(32) NULL UNIQUE,     -- e-Malkhana property barcode
  sha256             CHAR(64) NULL,               -- hash of plaintext file
  enc_sha256         CHAR(64) NULL,               -- hash of encrypted file (routine checks, no decryption)
  storage_uri        VARCHAR(255) NULL,
  file_name          VARCHAR(255) NULL,           -- original file name for download
  file_size          BIGINT NULL,
  status             ENUM('SEALED_PENDING','ACTIVE','IN_COURT','DISPOSED') NOT NULL DEFAULT 'SEALED_PENDING',
  INDEX ix_ev_case (case_id),
  INDEX ix_ev_parent (parent_evidence_id),
  -- Unit III: composite candidate key {case_id, item_no} — "item 3 of FIR CEN-130/2026",
  -- the natural key of the normalised seizure register (evidence_id is the surrogate PK).
  UNIQUE KEY uq_ev_case_item (case_id, item_no),
  CONSTRAINT ck_item_no CHECK (item_no >= 1),
  CONSTRAINT fk_ev_case   FOREIGN KEY (case_id) REFERENCES case_file(case_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ev_parent FOREIGN KEY (parent_evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ev_seizer FOREIGN KEY (seized_by) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT ck_digital_hashes CHECK (kind = 'PHYSICAL' OR
      (sha256 IS NOT NULL AND enc_sha256 IS NOT NULL AND storage_uri IS NOT NULL)),
  CONSTRAINT ck_sha_format CHECK (sha256 IS NULL OR sha256 REGEXP '^[0-9a-f]{64}$')
) ENGINE=InnoDB;

-- Unit I: M:N officer-witnesses-evidence; rule "witness <> seizing officer" is a trigger
CREATE TABLE seizure_witness (
  evidence_id BIGINT NOT NULL,
  officer_id  INT NOT NULL,
  signed_at   DATETIME(3) NOT NULL,
  PRIMARY KEY (evidence_id, officer_id),
  CONSTRAINT fk_sw_ev  FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_sw_off FOREIGN KEY (officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- custody_record — the custody chain of a PHYSICAL item.
-- Unit II: the constraints below make three custody rules declarative:
--  * uq_one_open : a STORED generated column is non-NULL only for the open
--                  record, and UNIQUE allows many NULLs -> at most ONE current
--                  holder per item (a partial unique index, MySQL style).
--  * uq_no_branch: each record can be the predecessor of at most one record
--                  -> the chain is a path, it can never fork.
--  * fk_prev_same: composite self-FK (evidence_id, prev_custody_id) ->
--                  (evidence_id, custody_id) -> predecessor must be the SAME item.
-- ---------------------------------------------------------------------
CREATE TABLE custody_record (
  custody_id        BIGINT AUTO_INCREMENT PRIMARY KEY,
  evidence_id       BIGINT NOT NULL,
  holder_officer_id INT NOT NULL,
  unit_id           INT NOT NULL,
  purpose           ENUM('SEIZURE','STORAGE','TRANSPORT','ANALYSIS','COURT') NOT NULL,
  received_at       DATETIME(3) NOT NULL,
  released_at       DATETIME(3) NULL,
  prev_custody_id   BIGINT NULL,
  open_evidence_id  BIGINT AS (IF(released_at IS NULL, evidence_id, NULL)) STORED,
  UNIQUE KEY uq_one_open (open_evidence_id),
  UNIQUE KEY uq_no_branch (prev_custody_id),
  UNIQUE KEY uq_ev_cust (evidence_id, custody_id),
  INDEX ix_cr_holder (holder_officer_id),
  CONSTRAINT fk_cr_ev     FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_cr_holder FOREIGN KEY (holder_officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT fk_cr_unit   FOREIGN KEY (unit_id) REFERENCES unit(unit_id) ON DELETE RESTRICT,
  CONSTRAINT fk_prev_same FOREIGN KEY (evidence_id, prev_custody_id)
      REFERENCES custody_record(evidence_id, custody_id) ON DELETE RESTRICT,
  CONSTRAINT ck_times CHECK (released_at IS NULL OR released_at >= received_at)
) ENGINE=InnoDB;

-- Unit I: WEAK entity — identified by its owner evidence + partial key share_index.
-- Only the hash of each Shamir share is stored; the share itself never touches a DB.
CREATE TABLE key_share (
  evidence_id       BIGINT NOT NULL,
  share_index       TINYINT NOT NULL,
  holder_officer_id INT NOT NULL,
  share_hash        CHAR(64) NOT NULL,
  PRIMARY KEY (evidence_id, share_index),
  CONSTRAINT fk_ks_ev  FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_ks_off FOREIGN KEY (holder_officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ks_idx CHECK (share_index BETWEEN 1 AND 5)
) ENGINE=InnoDB;

-- Append-only correction requests: a mistake is fixed by an approved entry, never by an edit.
-- Unit II: CHECK enforces separation of duties (maker <> checker).
CREATE TABLE correction (
  correction_id BIGINT AUTO_INCREMENT PRIMARY KEY,
  target_table  ENUM('evidence','custody_record','case_file') NOT NULL,
  target_id     BIGINT NOT NULL,
  field_name    VARCHAR(64) NOT NULL,
  old_value     VARCHAR(500) NULL,
  new_value     VARCHAR(500) NULL,
  reason        VARCHAR(500) NOT NULL,
  requested_by  INT NOT NULL,
  approved_by   INT NULL,
  status        ENUM('PENDING','APPROVED','REJECTED') NOT NULL DEFAULT 'PENDING',
  created_at    DATETIME(3) NOT NULL,
  decided_at    DATETIME(3) NULL,
  INDEX ix_corr_target (target_table, target_id),
  CONSTRAINT fk_corr_req FOREIGN KEY (requested_by) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT fk_corr_app FOREIGN KEY (approved_by) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT ck_maker_checker CHECK (approved_by IS NULL OR approved_by <> requested_by)
) ENGINE=InnoDB;

-- ledger_seq + ledger_head_hash: the external anchor printed on the certificate
CREATE TABLE court_submission (
  submission_id      BIGINT AUTO_INCREMENT PRIMARY KEY,
  evidence_id        BIGINT NOT NULL,
  court_unit_id      INT NOT NULL,
  submitted_by       INT NOT NULL,
  submitted_at       DATETIME(3) NOT NULL,
  certificate_sha256 CHAR(64) NOT NULL,
  ledger_seq         BIGINT NOT NULL,
  ledger_head_hash   CHAR(64) NOT NULL,
  CONSTRAINT fk_cs_ev    FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT,
  CONSTRAINT fk_cs_court FOREIGN KEY (court_unit_id) REFERENCES unit(unit_id) ON DELETE RESTRICT,
  CONSTRAINT fk_cs_by    FOREIGN KEY (submitted_by) REFERENCES officer(officer_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Every view / transfer / download and every REFUSED attempt.
CREATE TABLE access_log (
  log_id      BIGINT AUTO_INCREMENT PRIMARY KEY,
  officer_id  INT NULL,
  action      VARCHAR(40) NOT NULL,
  evidence_id BIGINT NULL,
  outcome     ENUM('OK','DENIED') NOT NULL,
  detail      VARCHAR(500) NULL,
  ip          VARCHAR(45) NULL,
  at          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  INDEX ix_al_officer_at (officer_id, at),
  INDEX ix_al_ev (evidence_id),
  CONSTRAINT fk_al_off FOREIGN KEY (officer_id) REFERENCES officer(officer_id) ON DELETE RESTRICT,
  CONSTRAINT fk_al_ev  FOREIGN KEY (evidence_id) REFERENCES evidence(evidence_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Vehicles allowed to post GPS pings (API key stored only as a SHA-256 hash)
CREATE TABLE transport_vehicle (
  vehicle_id   INT AUTO_INCREMENT PRIMARY KEY,
  reg_no       VARCHAR(20) NOT NULL UNIQUE,
  unit_id      INT NOT NULL,
  api_key_hash CHAR(64) NOT NULL UNIQUE,
  CONSTRAINT fk_tv_unit FOREIGN KEY (unit_id) REFERENCES unit(unit_id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Transactional outbox: written by triggers in the SAME transaction as the change,
-- shipped to the MongoDB hash-chained ledger by worker/ledger_worker.py.
CREATE TABLE ledger_outbox (
  outbox_id  BIGINT AUTO_INCREMENT PRIMARY KEY,   -- becomes ledger.seq
  table_name VARCHAR(40) NOT NULL,
  op         ENUM('INSERT','UPDATE') NOT NULL,
  pk_value   VARCHAR(64) NOT NULL,
  row_json   JSON NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  shipped_at DATETIME(3) NULL,
  INDEX ix_outbox_pending (shipped_at, outbox_id)
) ENGINE=InnoDB;
