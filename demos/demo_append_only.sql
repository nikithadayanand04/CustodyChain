-- Guarantee 2 — append-only history. Run as root (even root is refused by the triggers):
--   mysql -h 127.0.0.1 -P 3307 -u root -p custodychain < demos/demo_append_only.sql
-- or: make demo-append-only   (runs each statement and prints the error)

-- 1. Try to change who held an item (rewrite history)
UPDATE custody_record SET holder_officer_id = 2 WHERE custody_id = 1;

-- 2. Try to delete a custody record
DELETE FROM custody_record WHERE custody_id = 1;

-- 3. Try to re-open a closed record (released_at back to NULL)
UPDATE custody_record SET released_at = NULL WHERE custody_id = 1;

-- 4. Try to replace the hash of a digital item
UPDATE evidence SET sha256 = REPEAT('0', 64) WHERE kind = 'DIGITAL' LIMIT 1;

-- 5. Try to delete an access-log entry (hide a refused attempt)
DELETE FROM access_log WHERE outcome = 'DENIED' LIMIT 1;

-- 6. Try to approve your own correction (maker = checker)
UPDATE correction SET status = 'APPROVED', approved_by = requested_by, decided_at = NOW(3) WHERE status = 'PENDING' LIMIT 1;

-- 7. Try to give an item a second current holder
INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at)
SELECT evidence_id, holder_officer_id, unit_id, 'STORAGE', NOW(3) FROM custody_record WHERE released_at IS NULL LIMIT 1;

-- 8. The one legal change: nothing else is allowed. Show that the history is intact:
SELECT custody_id, evidence_id, holder_officer_id, purpose, received_at, released_at FROM custody_record WHERE custody_id = 1;
