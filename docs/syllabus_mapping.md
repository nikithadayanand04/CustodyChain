# Syllabus mapping — CD252IA Database Management Systems

Every row points at working code (line numbers generated from the source; all of it is exercised by `make test` or a demo).

| Unit | Concept | Where |
|---|---|---|
| I — ER model | Strong entities, 1:N relationships, total/partial participation | [`docs/er_diagram.mmd:3`](../docs/er_diagram.mmd#L3) |
| I — ER model | Weak entity (key_share: owner + partial key share_index) | [`db/mysql/01_schema.sql:166`](../db/mysql/01_schema.sql#L166) |
| I — ER model | Recursive (unary) relationship — provenance parent_evidence_id | [`db/mysql/01_schema.sql:114`](../db/mysql/01_schema.sql#L114) |
| I — ER model | M:N relationship with attribute (case_assignment.role_in_case) | [`db/mysql/01_schema.sql:81`](../db/mysql/01_schema.sql#L81) |
| II — Relational model & SQL | Composite candidate key UNIQUE(unit_id, fir_no) | [`db/mysql/01_schema.sql:65`](../db/mysql/01_schema.sql#L65) |
| II — Relational model & SQL | CHECK constraint (DIGITAL ⇒ hashes present) | [`db/mysql/01_schema.sql:116`](../db/mysql/01_schema.sql#L116) |
| II — Relational model & SQL | CHECK constraint for separation of duties (maker ≠ checker) | [`db/mysql/01_schema.sql:195`](../db/mysql/01_schema.sql#L195) |
| II — Relational model & SQL | Partial unique index via STORED generated column (one open holder) | [`db/mysql/01_schema.sql:151`](../db/mysql/01_schema.sql#L151) |
| II — Relational model & SQL | UNIQUE on prev pointer — chain cannot branch | [`db/mysql/01_schema.sql:153`](../db/mysql/01_schema.sql#L153) |
| II — Relational model & SQL | Composite self-referencing foreign key (prev must be same item) | [`db/mysql/01_schema.sql:159`](../db/mysql/01_schema.sql#L159) |
| II — Relational model & SQL | Referential integrity ON DELETE RESTRICT | [`db/mysql/01_schema.sql:30`](../db/mysql/01_schema.sql#L30) |
| II — Relational model & SQL | Triggers: append-only custody history (NULL-safe <=> comparison) | [`db/mysql/02_triggers.sql:28`](../db/mysql/02_triggers.sql#L28) |
| II — Relational model & SQL | Triggers: frozen identity/hash columns + witness rule | [`db/mysql/02_triggers.sql:80`](../db/mysql/02_triggers.sql#L80) |
| II — Relational model & SQL | Triggers: transactional outbox (JSON_OBJECT of NEW row) | [`db/mysql/02_triggers.sql:177`](../db/mysql/02_triggers.sql#L177) |
| II — Relational model & SQL | Views as external schema / security layer (projection hides password_hash) | [`db/mysql/03_views.sql:22`](../db/mysql/03_views.sql#L22) |
| II — Relational model & SQL | Stored function used for row-level security | [`db/mysql/04_procedures.sql:31`](../db/mysql/04_procedures.sql#L31) |
| II — Relational model & SQL | Stored procedures with SQL SECURITY DEFINER + own permission check | [`db/mysql/04_procedures.sql:17`](../db/mysql/04_procedures.sql#L17) |
| II — Relational model & SQL | Dynamic SQL: PREPARE … EXECUTE … USING (no concatenated values) | [`db/mysql/04_procedures.sql:425`](../db/mysql/04_procedures.sql#L425) |
| II — Relational model & SQL | Sort-column whitelist for dynamic ORDER BY | [`db/mysql/04_procedures.sql:412`](../db/mysql/04_procedures.sql#L412) |
| II — Relational model & SQL | GRANT / roles / least privilege (no table privileges for the app) | [`db/mysql/05_roles.sql:15`](../db/mysql/05_roles.sql#L15) |
| II — Relational model & SQL | Column-level privilege UPDATE(shipped_at) | [`db/mysql/05_roles.sql:47`](../db/mysql/05_roles.sql#L47) |
| II — Relational model & SQL | Injection attempts against the dynamic search (tests) | [`tests/test_mysql_core.py:234`](../tests/test_mysql_core.py#L234) |
| III — Queries & normalization | Relational algebra incl. DIVISION and set difference | [`docs/relational_algebra.md:18`](../docs/relational_algebra.md#L18) |
| III — Queries & normalization | Recursive CTE over custody chain | [`db/mysql/03_views.sql:103`](../db/mysql/03_views.sql#L103) |
| III — Queries & normalization | Recursive CTE over provenance tree | [`db/mysql/03_views.sql:179`](../db/mysql/03_views.sql#L179) |
| III — Queries & normalization | Window function LAG() — custody gap report | [`db/mysql/03_views.sql:132`](../db/mysql/03_views.sql#L132) |
| III — Queries & normalization | Window functions AVG() OVER / RANK() + TIMESTAMPDIFF | [`db/mysql/03_views.sql:140`](../db/mysql/03_views.sql#L140) |
| III — Queries & normalization | Set operation UNION + CROSS JOIN (case visibility) | [`db/mysql/03_views.sql:56`](../db/mysql/03_views.sql#L56) |
| III — Queries & normalization | GROUP BY with conditional aggregation | [`db/mysql/03_views.sql:152`](../db/mysql/03_views.sql#L152) |
| III — Queries & normalization | 1NF repair of multivalued 'sections' column | [`db/mysql/01_schema.sql:72`](../db/mysql/01_schema.sql#L72) |
| III — Queries & normalization | FDs, minimal cover, BCNF proof, lossless join, unit_id argument | [`docs/normalization.md:77`](../docs/normalization.md#L77) |
| IV — Transactions | Strict 2PL: SELECT … FOR UPDATE serialization point | [`db/mysql/04_procedures.sql:277`](../db/mysql/04_procedures.sql#L277) |
| IV — Transactions | Atomicity: EXIT HANDLER → ROLLBACK; RESIGNAL | [`db/mysql/04_procedures.sql:79`](../db/mysql/04_procedures.sql#L79) |
| IV — Transactions | Refused attempt logged in a separate transaction | [`app/audit.py:18`](../app/audit.py#L18) |
| IV — Transactions | 100 concurrent transfers → exactly one succeeds | [`tests/test_mysql_core.py:205`](../tests/test_mysql_core.py#L205) |
| IV — Transactions | Lock table (performance_schema.data_locks) + lock wait | [`demos/demo_race.py:3`](../demos/demo_race.py#L3) |
| IV — Transactions | Deadlock detection and victim rollback (error 1213) | [`demos/demo_deadlock.py:41`](../demos/demo_deadlock.py#L41) |
| IV — Transactions | Precedence graph, conflict serializability proof | [`docs/transactions.md:16`](../docs/transactions.md#L16) |
| IV — Transactions | Transactional outbox → idempotent shipping (crash-safe) | [`worker/ledger_worker.py:67`](../worker/ledger_worker.py#L67) |
| V — NoSQL | Bucket pattern ($push + $inc, 60-point cap) | [`app/transport.py:15`](../app/transport.py#L15) |
| V — NoSQL | $jsonSchema validator on common fields of polymorphic documents | [`db/mongo/schema.py:8`](../db/mongo/schema.py#L8) |
| V — NoSQL | 2dsphere geospatial index | [`db/mongo/schema.py:79`](../db/mongo/schema.py#L79) |
| V — NoSQL | TTL index (key-value sessions) | [`db/mongo/schema.py:90`](../db/mongo/schema.py#L90) |
| V — NoSQL | Custom role ledgerAppender (insert + find only) | [`db/mongo/schema.py:93`](../db/mongo/schema.py#L93) |
| V — NoSQL | Replica set rs0 with keyFile (3 members) | [`docker-compose.yml:41`](../docker-compose.yml#L41) |
| V — NoSQL | writeConcern majority for ledger appends | [`worker/ledger_worker.py:41`](../worker/ledger_worker.py#L41) |
| V — NoSQL | Automatic failover demo | [`demos/demo_failover.py:42`](../demos/demo_failover.py#L42) |
| V — NoSQL | MapReduce (map/shuffle/reduce) vs $group pipeline | [`demos/demo_mapreduce.py:22`](../demos/demo_mapreduce.py#L22) |
| V — NoSQL | Sharding design (hashed evidence_id; ledger unsharded) | [`docs/nosql_design.md:51`](../docs/nosql_design.md#L51) |
| Integrity | canonical_json (one function for worker, verifier, offline tool) | [`app/integrity.py:80`](../app/integrity.py#L80) |
| Integrity | Hash chain: hash = SHA256(prev_hash + canonical entry) | [`app/integrity.py:85`](../app/integrity.py#L85) |
| Integrity | External anchors file written after each batch | [`worker/ledger_worker.py:49`](../worker/ledger_worker.py#L49) |
| Integrity | Verify: 5 checks naming table/row/field/seq | [`app/integrity.py:185`](../app/integrity.py#L185) |
| Integrity | Offline verifier (no database access) | [`tools/verify_offline.py:24`](../tools/verify_offline.py#L24) |
| Security | bcrypt + lockout after 5 failures | [`app/auth.py:88`](../app/auth.py#L88) |
| Security | Lockout counter in the database | [`db/mysql/04_procedures.sql:46`](../db/mysql/04_procedures.sql#L46) |
| Security | CSRF, HttpOnly/SameSite cookies, CSP, 100 MB cap | [`app/__init__.py:17`](../app/__init__.py#L17) |
| Security | RBAC: 403 + DENIED access_log entry | [`app/auth.py:125`](../app/auth.py#L125) |
| Security | AES-256-GCM file encryption | [`app/crypto.py:26`](../app/crypto.py#L26) |
| Security | Shamir 3-of-5 split of the 32-byte key (two 16-byte halves) | [`app/crypto.py:71`](../app/crypto.py#L71) |
