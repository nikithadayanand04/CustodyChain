-- =====================================================================
-- CustodyChain — 05_roles.sql
-- Unit II: authorization — GRANT/REVOKE with MySQL 8 roles, principle of
-- least privilege. The web application has NO privileges on any table:
-- it can only EXECUTE the permission-checking procedures and SELECT views.
-- Login users (with passwords from .env) are created by scripts/setup.py
-- and receive exactly one of these roles as their default role.
-- =====================================================================
USE custodychain;

DROP ROLE IF EXISTS coc_app, coc_auditor, coc_worker, coc_verifier, coc_lab;
CREATE ROLE coc_app, coc_auditor, coc_worker, coc_verifier, coc_lab;

-- coc_app: procedures + views only (no INSERT/UPDATE/DELETE/SELECT on tables)
GRANT EXECUTE ON custodychain.* TO coc_app;
GRANT SELECT ON custodychain.v_jurisdictions        TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_units                TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_legal_sections       TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_officers             TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_officer_auth         TO coc_app;            -- login only (auditors never see hashes)
GRANT SELECT ON custodychain.v_vehicle_keys         TO coc_app;
GRANT SELECT ON custodychain.v_cases                TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_case_sections        TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_case_team            TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_case_access          TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_case_access_reason   TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_current_custody      TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_evidence_overview    TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_witnesses            TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_key_shares           TO coc_app;
GRANT SELECT ON custodychain.v_chain                TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_custody_gaps         TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_lab_turnaround       TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_items_per_custodian  TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_suspicious_access    TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_pending_outbox       TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_outbox_stats         TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_provenance           TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_access_log           TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_corrections          TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_court_submissions    TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_custody_events_daily TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_denied_daily         TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_kpis                 TO coc_app, coc_auditor;

-- coc_worker: may read the outbox and mark rows shipped — nothing else.
-- Column-level privilege: UPDATE is limited to the shipped_at column.
GRANT SELECT, UPDATE (shipped_at) ON custodychain.ledger_outbox TO coc_worker;

-- coc_verifier: read-only access to the ledgered base tables so Verify can
-- compare the raw rows (not a view that could be redefined) with the ledger.
GRANT SELECT ON custodychain.case_file        TO coc_verifier;
GRANT SELECT ON custodychain.evidence         TO coc_verifier;
GRANT SELECT ON custodychain.custody_record   TO coc_verifier;
GRANT SELECT ON custodychain.seizure_witness  TO coc_verifier;
GRANT SELECT ON custodychain.correction       TO coc_verifier;
GRANT SELECT ON custodychain.court_submission TO coc_verifier;
GRANT SELECT ON custodychain.key_share        TO coc_verifier;
GRANT SELECT ON custodychain.ledger_outbox    TO coc_verifier;

-- ---------- v2 (redesign) ----------
GRANT SELECT ON custodychain.v_custody_transfers TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_pending_acks      TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_integrity_checks  TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_activity          TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_case_activity     TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.physical_seal   TO coc_verifier;
GRANT SELECT ON custodychain.custody_ack     TO coc_verifier;
GRANT SELECT ON custodychain.integrity_check TO coc_verifier;

GRANT SELECT ON custodychain.v_backups         TO coc_app, coc_auditor;
GRANT SELECT ON custodychain.v_access_daily    TO coc_app, coc_auditor;

-- coc_lab: READ-ONLY account used by the DBMS Laboratory to show what the app account
-- never can — EXPLAIN ANALYZE on a table, row counts, and the InnoDB lock tables.
-- It has no INSERT/UPDATE/DELETE anywhere; the lab's writes go through procedures as coc_app.
GRANT SELECT ON custodychain.lab_access_bench TO coc_lab;
GRANT SELECT ON custodychain.evidence         TO coc_lab;
GRANT SELECT ON custodychain.custody_record   TO coc_lab;
GRANT SELECT ON custodychain.physical_seal    TO coc_lab;
GRANT SELECT ON custodychain.access_log       TO coc_lab;
GRANT SELECT ON custodychain.ledger_outbox    TO coc_lab;
GRANT SELECT ON performance_schema.data_locks      TO coc_lab;
GRANT SELECT ON performance_schema.data_lock_waits TO coc_lab;
