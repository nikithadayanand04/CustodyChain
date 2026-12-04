-- =====================================================================
-- CustodyChain — 03_views.sql
-- The application account (coc_app) has NO table privileges: it reads only
-- through these views and writes only through stored procedures.
-- Unit II : views as a security / external-schema layer (3-schema architecture)
-- Unit III: complex queries — joins, aggregation, recursive CTEs, window functions
-- =====================================================================
USE custodychain;

-- ---------- reference data ----------
CREATE OR REPLACE VIEW v_jurisdictions AS
  SELECT jurisdiction_id, state, district FROM jurisdiction;

CREATE OR REPLACE VIEW v_units AS
  SELECT u.unit_id, u.unit_name, u.unit_type, u.jurisdiction_id, j.state, j.district
  FROM unit u JOIN jurisdiction j ON j.jurisdiction_id = u.jurisdiction_id;

CREATE OR REPLACE VIEW v_legal_sections AS
  SELECT section_code, act, title FROM legal_section;

-- Projection hides password_hash from everything except the login view.
CREATE OR REPLACE VIEW v_officers AS
  SELECT o.officer_id, o.badge_no, o.full_name, o.designation, o.role, o.unit_id,
         u.unit_name, u.unit_type, o.is_active, o.failed_attempts, o.locked_until, o.created_at,
         j.jurisdiction_id, j.state, j.district
  FROM officer o JOIN unit u ON u.unit_id = o.unit_id
  JOIN jurisdiction j ON j.jurisdiction_id = u.jurisdiction_id;

CREATE OR REPLACE VIEW v_officer_auth AS
  SELECT officer_id, badge_no, full_name, role, unit_id, password_hash, is_active,
         failed_attempts, locked_until, COALESCE(locked_until > NOW(3), FALSE) AS is_locked
  FROM officer;

CREATE OR REPLACE VIEW v_vehicle_keys AS
  SELECT vehicle_id, reg_no, unit_id, api_key_hash FROM transport_vehicle;

-- ---------- cases ----------
CREATE OR REPLACE VIEW v_cases AS
  SELECT c.case_id, c.unit_id, u.unit_name, c.fir_no, c.title, c.summary, c.status, c.registered_on,
         c.lead_officer_id, o.full_name AS lead_name,
         (SELECT COUNT(*) FROM evidence e WHERE e.case_id = c.case_id) AS evidence_count,
         (SELECT GROUP_CONCAT(cs.section_code ORDER BY cs.section_code SEPARATOR ', ')
            FROM case_section cs WHERE cs.case_id = c.case_id) AS sections
  FROM case_file c
  JOIN unit u ON u.unit_id = c.unit_id
  JOIN officer o ON o.officer_id = c.lead_officer_id;

CREATE OR REPLACE VIEW v_case_sections AS
  SELECT cs.case_id, ls.section_code, ls.act, ls.title
  FROM case_section cs JOIN legal_section ls ON ls.section_code = cs.section_code;

CREATE OR REPLACE VIEW v_case_team AS
  SELECT ca.case_id, ca.officer_id, ca.role_in_case, o.full_name, o.badge_no, o.role, o.designation
  FROM case_assignment ca JOIN officer o ON o.officer_id = ca.officer_id;

-- Row-level visibility, with the REASON each officer may see each case.
-- Classification used throughout the system:
--   jurisdiction (state, district) -> unit (station | cyber_cell | malkhana | fsl | court) -> officer (role)
-- Access is granted by involvement, never by role alone:
--   ALL_CASES  ADMIN / AUDITOR oversee every case (CROSS JOIN)
--   STATION    an IO sees every FIR registered at their own police unit (station-level visibility)
--   LEAD/TEAM  the case's lead officer and the officers assigned to it
--   CUSTODY    anyone who has held one of the case's items (accountable for that hop)
--   COURT      court staff of a court the case's evidence was submitted to
-- Unit III: set operations (UNION ALL / UNION) and a CROSS JOIN for all-seeing roles.
-- The DBMS Laboratory sandbox case (LAB-0000) is excluded: it never appears among real investigations.
CREATE OR REPLACE VIEW v_case_access_reason AS
  SELECT acc.officer_id, acc.case_id, acc.reason FROM (
  SELECT o.officer_id, c.case_id, 'ALL_CASES' AS reason FROM officer o CROSS JOIN case_file c
    WHERE o.role IN ('ADMIN','AUDITOR')
  UNION ALL
  SELECT o.officer_id, c.case_id, 'STATION' FROM officer o JOIN case_file c ON c.unit_id = o.unit_id
    WHERE o.role = 'IO'
  UNION ALL
  SELECT c.lead_officer_id, c.case_id, 'LEAD' FROM case_file c
  UNION ALL
  SELECT ca.officer_id, ca.case_id, 'TEAM' FROM case_assignment ca WHERE ca.role_in_case <> 'LEAD'
  UNION ALL
  SELECT DISTINCT cr.holder_officer_id, e.case_id, 'CUSTODY' FROM custody_record cr
    JOIN evidence e ON e.evidence_id = cr.evidence_id
  UNION ALL
  SELECT DISTINCT o.officer_id, e.case_id, 'COURT' FROM court_submission s
    JOIN evidence e ON e.evidence_id = s.evidence_id
    JOIN officer o ON o.unit_id = s.court_unit_id AND o.role = 'COURT'
  ) acc JOIN case_file cf ON cf.case_id = acc.case_id WHERE cf.fir_no <> 'LAB-0000';

-- One row per (officer, case) pair: the UNION of all the reasons above.
CREATE OR REPLACE VIEW v_case_access AS
  SELECT DISTINCT officer_id, case_id FROM v_case_access_reason;

-- ---------- evidence ----------
CREATE OR REPLACE VIEW v_current_custody AS
  SELECT cr.custody_id, cr.evidence_id, cr.holder_officer_id, o.full_name AS holder_name,
         o.badge_no AS holder_badge, cr.unit_id, u.unit_name, u.unit_type, cr.purpose, cr.received_at
  FROM custody_record cr
  JOIN officer o ON o.officer_id = cr.holder_officer_id
  JOIN unit u ON u.unit_id = cr.unit_id
  WHERE cr.open_evidence_id IS NOT NULL;

CREATE OR REPLACE VIEW v_evidence_overview AS
  SELECT e.evidence_id, e.case_id, e.item_no, c.fir_no, c.title AS case_title, e.parent_evidence_id,
         e.kind, e.evidence_type, COALESCE(e.title, LEFT(e.description, 80)) AS title, e.description,
         e.seized_by, so.full_name AS seized_by_name,
         e.seized_at, e.seizure_place, e.sakshya_id, e.malkhana_barcode, e.sha256, e.enc_sha256,
         e.storage_uri, e.file_name, e.file_size, e.status,
         cc.custody_id AS current_custody_id, cc.holder_officer_id AS current_holder_id,
         cc.holder_name AS current_holder_name, cc.unit_name AS current_unit_name, cc.purpose AS current_purpose,
         (SELECT COUNT(*) FROM seizure_witness w WHERE w.evidence_id = e.evidence_id) AS witness_count,
         (SELECT COUNT(*) FROM evidence ch WHERE ch.parent_evidence_id = e.evidence_id) AS child_count,
         ps.seal_no, ps.packaging, ps.condition_note,
         ic.checked_at AS last_check_at, ic.result AS last_check_result,
         CASE WHEN e.kind = 'PHYSICAL' THEN 'PHYSICAL'
              WHEN ic.result IS NULL THEN 'UNVERIFIED'
              WHEN ic.result = 'FAIL' THEN 'FAILED'
              WHEN ic.checked_at < NOW(3) - INTERVAL 30 DAY THEN 'STALE'
              ELSE 'VERIFIED' END AS integrity_status
  FROM evidence e
  LEFT JOIN physical_seal ps ON ps.evidence_id = e.evidence_id
  LEFT JOIN integrity_check ic ON ic.check_id = (SELECT MAX(i2.check_id) FROM integrity_check i2
                                                  WHERE i2.evidence_id = e.evidence_id)
  JOIN case_file c ON c.case_id = e.case_id
  JOIN officer so ON so.officer_id = e.seized_by
  LEFT JOIN v_current_custody cc ON cc.evidence_id = e.evidence_id;

CREATE OR REPLACE VIEW v_witnesses AS
  SELECT w.evidence_id, w.officer_id, o.full_name, o.badge_no, w.signed_at
  FROM seizure_witness w JOIN officer o ON o.officer_id = w.officer_id;

CREATE OR REPLACE VIEW v_key_shares AS
  SELECT k.evidence_id, k.share_index, k.holder_officer_id, o.full_name AS holder_name, k.share_hash
  FROM key_share k JOIN officer o ON o.officer_id = k.holder_officer_id;

-- ---------- custody chain ----------
-- Unit III: RECURSIVE CTE — walk the chain from the seizure record along prev_custody_id.
CREATE OR REPLACE VIEW v_chain AS
  WITH RECURSIVE chain AS (
    SELECT cr.custody_id, cr.evidence_id, cr.holder_officer_id, cr.unit_id, cr.purpose,
           cr.received_at, cr.released_at, cr.prev_custody_id, 1 AS hop
    FROM custody_record cr WHERE cr.prev_custody_id IS NULL
    UNION ALL
    SELECT nx.custody_id, nx.evidence_id, nx.holder_officer_id, nx.unit_id, nx.purpose,
           nx.received_at, nx.released_at, nx.prev_custody_id, chain.hop + 1
    FROM custody_record nx JOIN chain ON nx.prev_custody_id = chain.custody_id
  )
  SELECT chain.*, o.full_name AS holder_name, o.badge_no AS holder_badge, o.role AS holder_role,
         u.unit_name, u.unit_type,
         pr.holder_officer_id AS prev_holder_id, po.full_name AS prev_holder_name,
         a.acknowledged_at, a.seal_intact AS ack_seal_intact, a.note AS ack_note
  FROM chain
  JOIN officer o ON o.officer_id = chain.holder_officer_id
  JOIN unit u ON u.unit_id = chain.unit_id
  LEFT JOIN custody_record pr ON pr.custody_id = chain.prev_custody_id
  LEFT JOIN officer po ON po.officer_id = pr.holder_officer_id
  LEFT JOIN custody_ack a ON a.custody_id = chain.custody_id;

-- Unit III: window function LAG() — flag a record whose received_at differs from the
-- previous holder's released_at (custody gap) or whose predecessor link is broken.
CREATE OR REPLACE VIEW v_custody_gaps AS
  SELECT g.*,
         CASE WHEN g.prev_released_at IS NULL AND g.prev_link IS NULL THEN 'START'
              WHEN g.prev_link <> g.prev_custody_id OR g.prev_custody_id IS NULL THEN 'BROKEN_LINK'
              WHEN g.prev_released_at IS NULL THEN 'OVERLAP'
              WHEN g.received_at <> g.prev_released_at THEN 'GAP'
              ELSE 'OK' END AS gap_status,
         TIMESTAMPDIFF(MINUTE, g.prev_released_at, g.received_at) AS gap_minutes
  FROM (
    SELECT cr.evidence_id, cr.custody_id, cr.prev_custody_id, cr.holder_officer_id, cr.received_at,
           cr.released_at,
           LAG(cr.released_at) OVER w AS prev_released_at,
           LAG(cr.custody_id)  OVER w AS prev_link
    FROM custody_record cr
    WINDOW w AS (PARTITION BY cr.evidence_id ORDER BY cr.received_at, cr.custody_id)
  ) g;

-- Unit III: window functions + TIMESTAMPDIFF — time each item spent at a lab (ANALYSIS
-- custody), with the per-lab average and a rank of the slowest jobs.
CREATE OR REPLACE VIEW v_lab_turnaround AS
  SELECT cr.custody_id, cr.evidence_id, u.unit_name AS lab, cr.received_at, cr.released_at,
         TIMESTAMPDIFF(HOUR, cr.received_at, COALESCE(cr.released_at, NOW(3))) AS hours_at_lab,
         ROUND(AVG(TIMESTAMPDIFF(HOUR, cr.received_at, COALESCE(cr.released_at, NOW(3))))
               OVER (PARTITION BY cr.unit_id), 1) AS lab_avg_hours,
         RANK() OVER (ORDER BY TIMESTAMPDIFF(HOUR, cr.received_at, COALESCE(cr.released_at, NOW(3))) DESC)
               AS slowest_rank,
         cr.released_at IS NULL AS in_progress
  FROM custody_record cr JOIN unit u ON u.unit_id = cr.unit_id
  WHERE cr.purpose = 'ANALYSIS';

-- Unit III: GROUP BY with conditional aggregation
CREATE OR REPLACE VIEW v_items_per_custodian AS
  SELECT o.officer_id, o.full_name, o.role, u.unit_name,
         SUM(cr.released_at IS NULL) AS items_now,
         COUNT(*) AS items_ever
  FROM custody_record cr
  JOIN officer o ON o.officer_id = cr.holder_officer_id
  JOIN unit u ON u.unit_id = o.unit_id
  GROUP BY o.officer_id, o.full_name, o.role, u.unit_name;

-- Unit III: GROUP BY ... HAVING-style flag — refused attempts per officer per day
CREATE OR REPLACE VIEW v_suspicious_access AS
  SELECT a.officer_id, o.full_name, o.badge_no, DATE(a.at) AS day, COUNT(*) AS denied_count,
         COUNT(*) >= 3 AS flagged
  FROM access_log a LEFT JOIN officer o ON o.officer_id = a.officer_id
  WHERE a.outcome = 'DENIED'
  GROUP BY a.officer_id, o.full_name, o.badge_no, DATE(a.at);

CREATE OR REPLACE VIEW v_pending_outbox AS
  SELECT outbox_id, table_name, op, pk_value, created_at,
         TIMESTAMPDIFF(SECOND, created_at, NOW(3)) AS age_seconds
  FROM ledger_outbox WHERE shipped_at IS NULL;

CREATE OR REPLACE VIEW v_outbox_stats AS
  SELECT COUNT(*) AS total, SUM(shipped_at IS NULL) AS pending, MAX(outbox_id) AS max_seq
  FROM ledger_outbox;

-- Unit III: RECURSIVE CTE over the self-referencing parent_evidence_id (provenance tree)
CREATE OR REPLACE VIEW v_provenance AS
  WITH RECURSIVE tree AS (
    SELECT e.evidence_id AS root_id, e.evidence_id, e.parent_evidence_id, 0 AS depth,
           CAST(LPAD(e.evidence_id, 10, '0') AS CHAR(1000)) AS path
    FROM evidence e WHERE e.parent_evidence_id IS NULL
    UNION ALL
    SELECT tree.root_id, ch.evidence_id, ch.parent_evidence_id, tree.depth + 1,
           CONCAT(tree.path, '/', LPAD(ch.evidence_id, 10, '0'))
    FROM evidence ch JOIN tree ON ch.parent_evidence_id = tree.evidence_id
  )
  SELECT tree.root_id, tree.evidence_id, tree.parent_evidence_id, tree.depth, tree.path,
         e.kind, e.evidence_type, e.description, e.sha256, e.status, e.case_id
  FROM tree JOIN evidence e ON e.evidence_id = tree.evidence_id;

-- ---------- audit / corrections / court ----------
CREATE OR REPLACE VIEW v_access_log AS
  SELECT a.log_id, a.officer_id, o.full_name, o.badge_no, o.role, a.action, a.evidence_id,
         a.outcome, a.detail, a.ip, a.at
  FROM access_log a LEFT JOIN officer o ON o.officer_id = a.officer_id;

CREATE OR REPLACE VIEW v_corrections AS
  SELECT c.correction_id, c.target_table, c.target_id, c.field_name, c.old_value, c.new_value,
         c.reason, c.requested_by, r.full_name AS requested_by_name, c.approved_by,
         a.full_name AS approved_by_name, c.status, c.created_at, c.decided_at,
         CASE c.target_table
           WHEN 'evidence' THEN (SELECT e.case_id FROM evidence e WHERE e.evidence_id = c.target_id)
           WHEN 'case_file' THEN c.target_id
           WHEN 'custody_record' THEN (SELECT e.case_id FROM custody_record cr
                                       JOIN evidence e ON e.evidence_id = cr.evidence_id
                                       WHERE cr.custody_id = c.target_id)
         END AS case_id,
         CASE c.target_table
           WHEN 'evidence' THEN c.target_id
           WHEN 'custody_record' THEN (SELECT cr.evidence_id FROM custody_record cr WHERE cr.custody_id = c.target_id)
         END AS evidence_id
  FROM correction c
  JOIN officer r ON r.officer_id = c.requested_by
  LEFT JOIN officer a ON a.officer_id = c.approved_by;

CREATE OR REPLACE VIEW v_court_submissions AS
  SELECT s.submission_id, s.evidence_id, e.case_id, s.court_unit_id, u.unit_name AS court_name,
         s.submitted_by, o.full_name AS submitted_by_name, s.submitted_at, s.certificate_sha256,
         s.ledger_seq, s.ledger_head_hash
  FROM court_submission s
  JOIN evidence e ON e.evidence_id = s.evidence_id
  JOIN unit u ON u.unit_id = s.court_unit_id
  JOIN officer o ON o.officer_id = s.submitted_by;

-- ---------- dashboard ----------
CREATE OR REPLACE VIEW v_custody_events_daily AS
  SELECT DATE(received_at) AS day, purpose, COUNT(*) AS events
  FROM custody_record GROUP BY DATE(received_at), purpose;

CREATE OR REPLACE VIEW v_denied_daily AS
  SELECT DATE(at) AS day, COUNT(*) AS denied FROM access_log WHERE outcome = 'DENIED' GROUP BY DATE(at);

CREATE OR REPLACE VIEW v_kpis AS
  SELECT (SELECT COUNT(*) FROM case_file WHERE status <> 'CLOSED' AND fir_no <> 'LAB-0000') AS open_cases,
         (SELECT COUNT(*) FROM evidence e JOIN case_file c ON c.case_id = e.case_id WHERE c.fir_no <> 'LAB-0000')
           AS evidence_items,
         (SELECT COUNT(*) FROM custody_record WHERE purpose = 'TRANSPORT' AND released_at IS NULL) AS in_transit,
         (SELECT COUNT(*) FROM custody_record WHERE purpose = 'ANALYSIS' AND released_at IS NULL) AS at_lab,
         (SELECT COUNT(*) FROM correction WHERE status = 'PENDING') AS pending_corrections,
         (SELECT COUNT(*) FROM access_log WHERE outcome = 'DENIED' AND at >= NOW(3) - INTERVAL 7 DAY) AS denied_7d,
         (SELECT COUNT(*) FROM court_submission) AS court_submissions,
         (SELECT COUNT(*) FROM ledger_outbox WHERE shipped_at IS NULL) AS outbox_pending;

-- =====================================================================
-- v2 (redesign) views
-- =====================================================================

-- One row per custody hand-over (edge of the custody network graph).
CREATE OR REPLACE VIEW v_custody_transfers AS
  SELECT cr.custody_id, cr.evidence_id, e.case_id, cr.purpose, cr.received_at,
         pr.holder_officer_id AS from_officer_id, fo.full_name AS from_name, fo.role AS from_role,
         cr.holder_officer_id AS to_officer_id, t.full_name AS to_name, t.role AS to_role,
         u.unit_name, a.acknowledged_at
  FROM custody_record cr
  JOIN evidence e ON e.evidence_id = cr.evidence_id
  JOIN custody_record pr ON pr.custody_id = cr.prev_custody_id
  JOIN officer fo ON fo.officer_id = pr.holder_officer_id
  JOIN officer t ON t.officer_id = cr.holder_officer_id
  JOIN unit u ON u.unit_id = cr.unit_id
  LEFT JOIN custody_ack a ON a.custody_id = cr.custody_id;

-- Hand-overs waiting for the receiver's acknowledgement (open records only).
CREATE OR REPLACE VIEW v_pending_acks AS
  SELECT cr.custody_id, cr.evidence_id, cr.holder_officer_id, cr.purpose, cr.received_at,
         COALESCE(e.title, LEFT(e.description, 80)) AS title, e.case_id
  FROM custody_record cr
  JOIN evidence e ON e.evidence_id = cr.evidence_id
  LEFT JOIN custody_ack a ON a.custody_id = cr.custody_id
  WHERE cr.released_at IS NULL AND cr.prev_custody_id IS NOT NULL AND a.custody_id IS NULL;

CREATE OR REPLACE VIEW v_integrity_checks AS
  SELECT ic.check_id, ic.evidence_id, ic.scope, ic.result, ic.checks_passed, ic.checks_total, ic.ledger_seq,
         ic.detail, ic.checked_by, o.full_name AS checked_by_name, ic.checked_at
  FROM integrity_check ic JOIN officer o ON o.officer_id = ic.checked_by;

-- Unit III: UNION ALL of six event sources into one investigation activity stream.
CREATE OR REPLACE VIEW v_activity AS
  SELECT e.seized_at AS at, 'REGISTERED' AS kind, e.case_id, e.evidence_id, e.seized_by AS officer_id,
         o.full_name AS officer_name, NULL AS counterpart, COALESCE(e.title, LEFT(e.description, 80)) AS detail
  FROM evidence e JOIN officer o ON o.officer_id = e.seized_by
  UNION ALL
  SELECT t.received_at, 'TRANSFER', t.case_id, t.evidence_id, t.from_officer_id, t.from_name, t.to_name, t.purpose
  FROM v_custody_transfers t
  UNION ALL
  SELECT a.acknowledged_at, 'ACKNOWLEDGED', e.case_id, cr.evidence_id, a.acknowledged_by, o.full_name, NULL,
         IF(a.seal_intact, 'seal intact on receipt', 'SEAL NOT INTACT on receipt')
  FROM custody_ack a JOIN custody_record cr ON cr.custody_id = a.custody_id
  JOIN evidence e ON e.evidence_id = cr.evidence_id JOIN officer o ON o.officer_id = a.acknowledged_by
  UNION ALL
  SELECT ic.checked_at, 'VERIFIED', e.case_id, ic.evidence_id, ic.checked_by, o.full_name, NULL,
         CONCAT(ic.result, ' · ', ic.checks_passed, '/', ic.checks_total, ' checks')
  FROM integrity_check ic JOIN evidence e ON e.evidence_id = ic.evidence_id JOIN officer o ON o.officer_id = ic.checked_by
  UNION ALL
  SELECT c.created_at, 'CORRECTION_REQUESTED', v.case_id, v.evidence_id, c.requested_by, o.full_name, NULL,
         CONCAT(c.target_table, '.', c.field_name)
  FROM correction c JOIN v_corrections v ON v.correction_id = c.correction_id JOIN officer o ON o.officer_id = c.requested_by
  UNION ALL
  SELECT c.decided_at, CONCAT('CORRECTION_', c.status), v.case_id, v.evidence_id, c.approved_by, o.full_name, NULL,
         CONCAT(c.target_table, '.', c.field_name)
  FROM correction c JOIN v_corrections v ON v.correction_id = c.correction_id JOIN officer o ON o.officer_id = c.approved_by
  WHERE c.decided_at IS NOT NULL
  UNION ALL
  SELECT s.submitted_at, 'COURT_SUBMITTED', e.case_id, s.evidence_id, s.submitted_by, o.full_name, u.unit_name,
         CONCAT('anchor block ', s.ledger_seq)
  FROM court_submission s JOIN evidence e ON e.evidence_id = s.evidence_id
  JOIN officer o ON o.officer_id = s.submitted_by JOIN unit u ON u.unit_id = s.court_unit_id;

CREATE OR REPLACE VIEW v_case_activity AS
  SELECT case_id, MAX(at) AS last_activity, COUNT(*) AS events FROM v_activity GROUP BY case_id;

CREATE OR REPLACE VIEW v_backups AS
  SELECT b.*, o.full_name AS started_by_name FROM backup_run b JOIN officer o ON o.officer_id = b.started_by;

-- Unit III aggregate view feeding the access-anomaly model (app/anomaly.py): one row per
-- officer per day with behavioural features. GROUP BY + conditional SUM(CASE …).
CREATE OR REPLACE VIEW v_access_daily AS
  SELECT a.officer_id, o.full_name, o.badge_no, o.role, DATE(a.at) AS day,
         COUNT(*) AS actions,
         SUM(a.outcome = 'DENIED') AS denied,
         COUNT(DISTINCT a.evidence_id) AS items,
         SUM(a.action IN ('DOWNLOAD','DECRYPT','EXPORT_PDF','CERTIFICATE')) AS downloads,
         SUM(HOUR(a.at) < 7 OR HOUR(a.at) >= 21) AS off_hours,
         COUNT(DISTINCT a.ip) AS ips
  FROM access_log a JOIN officer o ON o.officer_id = a.officer_id
  WHERE o.badge_no NOT LIKE 'LAB-%'
  GROUP BY a.officer_id, o.full_name, o.badge_no, o.role, DATE(a.at);
