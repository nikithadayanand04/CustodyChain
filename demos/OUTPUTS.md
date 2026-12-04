# Demo outputs

Recorded by `python demos/run_all.py` on 2026-12-03 02:04 against the seeded database (`make setup && make seed`).

## Append-only history (as root)

`python demos/run_sql_demo.py demos/demo_append_only.sql`

```text

== demos/demo_append_only.sql (as MySQL root) ==
-> 1. Try to change who held an item (rewrite history)
   UPDATE custody_record SET holder_officer_id = 2 WHERE custody_id = 1
   OK  refused — ERROR 1644 (45000): custody_record is append-only: only closing an open record is allowed; file a correction instead
-> 2. Try to delete a custody record
   DELETE FROM custody_record WHERE custody_id = 1
   OK  refused — ERROR 1644 (45000): custody_record is append-only: rows can never be deleted
-> 3. Try to re-open a closed record (released_at back to NULL)
   UPDATE custody_record SET released_at = NULL WHERE custody_id = 1
   OK  refused — ERROR 1644 (45000): custody_record is append-only: only closing an open record is allowed; file a correction instead
-> 4. Try to replace the hash of a digital item
   UPDATE evidence SET sha256 = REPEAT('0', 64) WHERE kind = 'DIGITAL' LIMIT 1
   OK  refused — ERROR 1644 (45000): evidence identity and hash columns are frozen; only status may change
-> 5. Try to delete an access-log entry (hide a refused attempt)
   DELETE FROM access_log WHERE outcome = 'DENIED' LIMIT 1
   OK  refused — ERROR 1644 (45000): access_log is append-only
-> 6. Try to approve your own correction (maker = checker)
   UPDATE correction SET status = 'APPROVED', approved_by = requested_by, decided_at = NOW(3) WHERE status = 'PENDING' LIMIT 1
   OK  refused — ERROR 3819 (HY000): Check constraint 'ck_maker_checker' is violated.
-> 7. Try to give an item a second current holder
   INSERT INTO custody_record(evidence_id, holder_officer_id, unit_id, purpose, received_at) SELECT evidence_id, holder_officer_id, unit_id, 'S
   OK  refused — ERROR 1062 (23000): Duplicate entry '2' for key 'custody_record.uq_one_open'
-> 8. The one legal change: nothing else is allowed. Show that the history is intact:
   SELECT custody_id, evidence_id, holder_officer_id, purpose, received_at, released_at FROM custody_record WHERE custody_id = 1
   OK  (1, 1, 2, 'SEIZURE', datetime.datetime(2026, 9, 10, 12, 20), datetime.datetime(2026, 9, 10, 15, 20))
```

## Race: two simultaneous transfers + data_locks

`python demos/demo_race.py`

```text

== Race: two simultaneous transfers of one item ==
   item #2 (Airtel SIM, ICCID ending 5521, from the Redmi phon…) is held by HC Manjunath Gowda
-> T1 hands it to another custodian (STORAGE) while T2 hands it to a driver (TRANSPORT) — same instant
   OK  T1: SUCCEEDED in 1.3 ms
   XX  T2: REFUSED: Only the current holder can transfer
   OK  exactly 1 transfer succeeded; item #2 has 1 open custody record

== Strict 2PL: the locks while T1 is inside the transfer ==
-> T1: START TRANSACTION; SELECT … FROM evidence WHERE evidence_id = ? FOR UPDATE   (serialization point)
-> T1: SELECT … FROM custody_record WHERE open_evidence_id = ? FOR UPDATE
   trx             table           index         type   mode                  status   data
   84427           custody_record  None          TABLE  IX                    GRANTED  None
   84427           custody_record  uq_one_open   RECORD X,GAP                 GRANTED  2, 64
   84427           custody_record  uq_one_open   RECORD X,REC_NOT_GAP         GRANTED  2, 64
   84427           custody_record  PRIMARY       RECORD X,REC_NOT_GAP         GRANTED  64
   84427           evidence        None          TABLE  IX                    GRANTED  None
   84427           evidence        PRIMARY       RECORD X,REC_NOT_GAP         GRANTED  2
   84428           evidence        None          TABLE  IX                    GRANTED  None
   84428           evidence        PRIMARY       RECORD X,REC_NOT_GAP         WAITING  2
   OK  1 lock wait(s): T2 (sp_transfer) is blocked on T1's X lock on the evidence row
-> T1: ROLLBACK (releases all locks at once — the shrinking phase)
   OK  T2 then ran and succeeded after waiting 821 ms
```

## Deadlock detection

`python demos/demo_deadlock.py`

```text

== Deadlock detection ==
-> T1 locks evidence #1; T2 locks evidence #2
-> T1 now wants #2 (held by T2) …
-> … and T2 wants #1 (held by T1)  ->  cycle T1 -> T2 -> T1
   OK  T1: got the lock
   XX  T2: ERROR 1213: Deadlock found when trying to get lock; try restarting transaction
-> SHOW ENGINE INNODB STATUS — LATEST DETECTED DEADLOCK (excerpt)
   LATEST DETECTED DEADLOCK
   *** (1) TRANSACTION:
   TRANSACTION 84454, ACTIVE 0 sec starting index read
   SELECT evidence_id FROM evidence WHERE evidence_id = 2 FOR UPDATE
   *** (1) HOLDS THE LOCK(S):
   RECORD LOCKS space id 1741 page no 4 n bits 104 index PRIMARY of table `custodychain_test`.`evidence` trx id 84454 lock_mode X locks rec but not gap
   *** (1) WAITING FOR THIS LOCK TO BE GRANTED:
   RECORD LOCKS space id 1741 page no 4 n bits 104 index PRIMARY of table `custodychain_test`.`evidence` trx id 84454 lock_mode X locks rec but not gap w
   *** (2) TRANSACTION:
   TRANSACTION 84455, ACTIVE 0 sec starting index read
   SELECT evidence_id FROM evidence WHERE evidence_id = 1 FOR UPDATE
   *** (2) HOLDS THE LOCK(S):
   RECORD LOCKS space id 1741 page no 4 n bits 104 index PRIMARY of table `custodychain_test`.`evidence` trx id 84455 lock_mode X locks rec but not gap
   *** (2) WAITING FOR THIS LOCK TO BE GRANTED:
   RECORD LOCKS space id 1741 page no 4 n bits 104 index PRIMARY of table `custodychain_test`.`evidence` trx id 84455 lock_mode X locks rec but not gap w
   *** WE ROLL BACK TRANSACTION (2)
   OK  InnoDB chose a victim, rolled it back and let the other transaction continue — no manual intervention
```

## Tamper 1: root edits MySQL

`python demos/demo_tamper.py`

```text

== Tamper demo 1 — a root user edits MySQL directly ==
   custody #5 of item #1 was held by HC Manjunath Gowda
-> Verify before tampering
   [PASS] Ledger hash chain is internally consistent — Recomputed 325 block hashes and links.
   [PASS] Ledger matches the external anchors — Checked 6 anchors from anchors.jsonl.
   [PASS] MySQL rows match their latest ledger snapshot — Compared 14 rows field by field.
   [PASS] Encrypted files match their recorded hashes — Hashed 0 encrypted file(s) without decrypting them.
   [PASS] Custody chains have no gaps or branches — Walked every custody chain in order.
   => ALL CHECKS PASSED
-> As root: make it look as if Lab Investigator (bot) held the item
  [root] DROP TRIGGER trg_cr_before_update
  [root] DROP TRIGGER trg_ob_cr_upd
  [root] UPDATE custody_record SET holder_officer_id = %s WHERE custody_id = %s  -- 1 row(s) changed
  [root] re-created trigger trg_cr_before_update
  [root] re-created trigger trg_ob_cr_upd
-> Verify after tampering
   [PASS] Ledger hash chain is internally consistent — Recomputed 325 block hashes and links.
   [PASS] Ledger matches the external anchors — Checked 6 anchors from anchors.jsonl.
   [FAIL] MySQL rows match their latest ledger snapshot — Compared 14 rows field by field.
          custody_record 5.holder_officer_id was changed directly in MySQL (ledger block 33 says 9, MySQL has 16)
          table=custody_record row=5 field=holder_officer_id seq=33 expected=9 found=16
   [PASS] Encrypted files match their recorded hashes — Hashed 0 encrypted file(s) without decrypting them.
   [PASS] Custody chains have no gaps or branches — Walked every custody chain in order.
   => TAMPERING DETECTED
-> Restore the original value (same root technique) so the demo can be repeated
   [PASS] Ledger hash chain is internally consistent — Recomputed 325 block hashes and links.
   [PASS] Ledger matches the external anchors — Checked 6 anchors from anchors.jsonl.
   [PASS] MySQL rows match their latest ledger snapshot — Compared 14 rows field by field.
   [PASS] Encrypted files match their recorded hashes — Hashed 0 encrypted file(s) without decrypting them.
   [PASS] Custody chains have no gaps or branches — Walked every custody chain in order.
   => ALL CHECKS PASSED
```

## Tamper 2: root rewrites MySQL and the Mongo hash chain

`python demos/demo_tamper_full.py`

```text

== Tamper demo 2 — root rewrites MySQL AND the MongoDB hash chain ==
   custody #9 (item #1) — analysed by Dr. Sneha Iyer
-> 1) MySQL: claim Vikram Shetty did the analysis
  [root] DROP TRIGGER trg_cr_before_update
  [root] DROP TRIGGER trg_ob_cr_upd
  [root] UPDATE custody_record SET holder_officer_id = %s WHERE custody_id = %s  -- 1 row(s) changed
  [root] re-created trigger trg_cr_before_update
  [root] re-created trigger trg_ob_cr_upd
-> 2) MongoDB: rewrite the ledger to match and re-hash every later block
  [mongo root] rewrote ledger block 55 (custody_record 9.holder_officer_id = 8) and re-hashed 271 block(s) up to seq 325
-> Verify
   [PASS] Ledger hash chain is internally consistent — Recomputed 325 block hashes and links.
   [FAIL] Ledger matches the external anchors — Checked 6 anchors from anchors.jsonl.
          Ledger block 58 differs from the hash anchored outside the database at 2026-12-03T02:04:37.121 — the ledger was rewritten
          table=custody_record row=11 field=hash seq=58 expected=bcee23b63bd958e89c21930da04c59542857ea2242ec6c3ca740db0bd0633452 found=472456869c5a4b661fdb65ad70de5005f65749be3ed6e80de1bdcc81747d82c1
          Ledger block 61 differs from the hash anchored outside the database at 2026-12-03T02:04:37.194 — the ledger was rewritten
          table=case_file row=1 field=hash seq=61 expected=91e383fb124b025a0eac1b1111f2767f9f5db449f1ed464e0a3d6667c81a17bb found=794853309e352455228e07e409393c59b6eb828cd0f4e35dacf93e9d8e6c0a3f
          Ledger block 99 differs from the hash anchored outside the database at 2026-12-03T02:04:38.076 — the ledger was rewritten
          table=key_share row=11:5 field=hash seq=99 expected=c1401052ddefe5ea9d9dc436289b385540e919a4f1bffe61de234fbd9d31b2e9 found=1cf23cfcaf07133ae97dbe123fdbd6d3c55f3bf960371ffcc4e0d32e8feb9859
   [PASS] MySQL rows match their latest ledger snapshot — Compared 14 rows field by field.
   [PASS] Encrypted files match their recorded hashes — Hashed 0 encrypted file(s) without decrypting them.
   [PASS] Custody chains have no gaps or branches — Walked every custody chain in order.
   => TAMPERING DETECTED
-> Independent check with tools/verify_offline.py (no database access)
   chain failures: 0 · anchor failures: 6
   - seq 58: Ledger block 58 differs from the hash anchored outside the database at 2026-12-03T02:04:37.121 — the ledger was rewritten
   - seq 61: Ledger block 61 differs from the hash anchored outside the database at 2026-12-03T02:04:37.194 — the ledger was rewritten
   RESULT: TAMPERING DETECTED
-> Restore both databases (rewrite back) so the demo can be repeated
   [PASS] Ledger hash chain is internally consistent — Recomputed 325 block hashes and links.
   [PASS] Ledger matches the external anchors — Checked 6 anchors from anchors.jsonl.
   [PASS] MySQL rows match their latest ledger snapshot — Compared 14 rows field by field.
   [PASS] Encrypted files match their recorded hashes — Hashed 0 encrypted file(s) without decrypting them.
   [PASS] Custody chains have no gaps or branches — Walked every custody chain in order.
   => ALL CHECKS PASSED
```

## MapReduce vs aggregation pipeline

`python demos/demo_mapreduce.py`

```text

== MapReduce vs aggregation pipeline — seal breaks per driver / vehicle ==
-> 32 bucket documents (one per transport leg per hour)
   map emitted 399 pairs -> shuffle produced 3 keys -> reduce
   pipeline: $unwind points -> $facet{ $match seal_intact=false -> $group by custody_id / vehicle }
-> Results side by side
   key                                MapReduce    $group
   all pings                                377       377
   driver: HC Naveen Kumar                   11        11
   vehicle: KA-01-G-4521                     11        11
   OK  both methods agree
```

## GPS simulator with seal break

`python demos/gps_simulator.py --seal-break --fast --base http://127.0.0.1:5061`

```text

== GPS simulator — vehicle KA-01-G-4521, custody leg #33 (item #20) ==
-> A ping with a wrong API key is refused
   OK  HTTP 401: Unknown vehicle API key.
-> Driving to the Central Malkhana
   OK  ping 1: 12.9690,77.5880 seal=intact -> HTTP 200
   OK  ping 2: 12.9672,77.5852 seal=intact -> HTTP 200
   OK  ping 3: 12.9658,77.5823 seal=intact -> HTTP 200
   OK  ping 4: 12.9641,77.5802 seal=BROKEN -> HTTP 200
   OK  ping 5: 12.9622,77.5781 seal=BROKEN -> HTTP 200
   OK  ping 6: 12.9609,77.5760 seal=BROKEN -> HTTP 200
   OK  ping 7: 12.9594,77.5737 seal=BROKEN -> HTTP 200
```

## Replica-set failover

`python demos/demo_failover.py`

```text

== MongoDB replica-set failover ==
   before: 127.0.0.1:27031=PRIMARY, 127.0.0.1:27032=SECONDARY, 127.0.0.1:27033=SECONDARY
-> Stopping the PRIMARY 127.0.0.1:27031
   OK  127.0.0.1:27031 is down; 127.0.0.1:27032 was elected PRIMARY (16.4 s after the stop command)
   during: 127.0.0.1:27031=(not reachable/healthy), 127.0.0.1:27032=PRIMARY, 127.0.0.1:27033=SECONDARY
-> The application keeps working on the new primary
   OK  GPS ping stored for custody #33 (retryable write)
   OK  a correction request committed in MySQL and 1 ledger block(s) appended with writeConcern majority
-> Restarting 127.0.0.1:27031
   after: 127.0.0.1:27031=SECONDARY, 127.0.0.1:27032=PRIMARY, 127.0.0.1:27033=SECONDARY
   OK  the old primary rejoined and caught up from the oplog (with priority 2 it takes PRIMARY back shortly)
```
