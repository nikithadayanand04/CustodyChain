# Normalization — from the paper register to BCNF

## 1. The starting relation (the paper "property register")

A station's evidence register, typed into one spreadsheet, gives one wide relation
(underlined = what identifies a line in the register):

```
REGISTER(fir_no, station, district, state, case_title, sections*, lead_officer, lead_badge,
         item_no, item_desc, kind, type, seized_by_badge, seized_by_name, seized_at, place,
         sha256, witness_badges*, holder_badge, holder_name, holder_unit, purpose, received_at, released_at)
```

Problems: `sections*` and `witness_badges*` are **multivalued** (violates 1NF); officer names repeat on
every line (update anomaly); a case cannot be recorded before its first item (insertion anomaly);
deleting the last item of a case loses the case (deletion anomaly).

**1NF.** Repeating groups become their own relations: `CASE_SECTION(case, section_code)` and
`SEIZURE_WITNESS(item, officer, signed_at)`; each custody hand-over becomes one row of
`CUSTODY(item, holder, unit, purpose, received_at, released_at)` instead of columns on the item line.

## 2. Functional dependencies of the 1NF relation (surrogate keys added)

```
F1  state, district            -> jurisdiction_id          F2  jurisdiction_id -> state, district
F3  jurisdiction_id, unit_name -> unit_id                  F4  unit_id -> jurisdiction_id, unit_name, unit_type
F5  badge_no -> officer_id                                 F6  officer_id -> badge_no, full_name, designation, role, unit_id, …
F7  unit_id, fir_no -> case_id                             F8  case_id -> unit_id, fir_no, title, status, registered_on, lead_officer_id
F9  evidence_id -> case_id, parent_evidence_id, kind, type, description, seized_by, seized_at, place,
                   sakshya_id, malkhana_barcode, sha256, enc_sha256, storage_uri, file_name, file_size, status
F10 sakshya_id -> evidence_id     F11 malkhana_barcode -> evidence_id   (both nullable candidate keys)
F12 custody_id -> evidence_id, holder_officer_id, unit_id, purpose, received_at, released_at, prev_custody_id
F13 prev_custody_id -> custody_id   (a record has at most one successor: UNIQUE)
F14 evidence_id, share_index -> holder_officer_id, share_hash
F15 correction_id -> target_table, target_id, field_name, old/new value, reason, requested_by, approved_by, status, …
F16 submission_id -> evidence_id, court_unit_id, submitted_by, submitted_at, certificate_sha256, ledger_seq, ledger_head_hash
F17 log_id -> officer_id, action, evidence_id, outcome, detail, ip, at
F18 section_code -> act, title
```

The transitive chains in the 1NF register (`item → fir_no → station → district → state`,
`item → seized_by_badge → seized_by_name`) are what the decomposition removes.

## 3. Minimal cover

Right sides split to single attributes; no extraneous left-side attribute exists because every
left side is either a single attribute or a declared composite key whose parts are individually
non-determining (`unit_id` alone does not determine a case; `fir_no` alone does not — FIR numbers
restart per station; `evidence_id` alone does not determine a key share). Redundant FDs removed:
`evidence_id → unit_id` is implied by `evidence_id → case_id` and `case_id → unit_id`, so it is
**not** stored in `evidence`. `F5/F6`, `F10/F11`, `F1/F2` are kept as key ↔ key equivalences.

## 4. Per-table candidate keys and normal form

For each table: the FDs that hold on it, its candidate keys, and why every determinant is a
superkey (⇒ **BCNF**, which implies 3NF and 2NF).

| Table | FDs holding on the table | Candidate keys | BCNF argument |
|---|---|---|---|
| `jurisdiction` | F1, F2 | {jurisdiction_id}, {state, district} | both determinants are candidate keys |
| `unit` | F3, F4 | {unit_id}, {jurisdiction_id, unit_name} | both determinants are keys |
| `officer` | F5, F6 | {officer_id}, {badge_no} | both determinants are keys; `unit_id → …` does **not** hold inside `officer` (unit attributes live in `unit`) |
| `legal_section` | F18 | {section_code} | only determinant is the key |
| `case_file` | F7, F8 | {case_id}, {unit_id, fir_no} | both determinants are keys |
| `case_section` | none non-trivial | {case_id, section_code} | all-key relation |
| `case_assignment` | case_id, officer_id → role_in_case | {case_id, officer_id} | determinant is the key |
| `evidence` | F9, F10, F11 | {evidence_id}, {sakshya_id}*, {malkhana_barcode}* | every determinant is a key (*nullable keys enforced by UNIQUE) |
| `seizure_witness` | evidence_id, officer_id → signed_at | {evidence_id, officer_id} | determinant is the key |
| `custody_record` | F12, F13 | {custody_id}, {prev_custody_id} (when non-null) | see §5 for `unit_id`; `open_evidence_id` is a **generated** column, derived not stored independently |
| `key_share` | F14 | {evidence_id, share_index} | weak entity; determinant is the key |
| `correction` | F15 | {correction_id} | determinant is the key |
| `court_submission` | F16 | {submission_id} | determinant is the key |
| `access_log` | F17 | {log_id} | determinant is the key |
| `transport_vehicle` | vehicle_id → …, reg_no → vehicle_id, api_key_hash → vehicle_id | {vehicle_id}, {reg_no}, {api_key_hash} | all determinants are keys |
| `ledger_outbox` | outbox_id → … | {outbox_id} | determinant is the key |

## 5. Why `custody_record.unit_id` is not a transitive dependency

A tempting FD is `holder_officer_id → unit_id` (the holder's unit), which would make
`custody_id → holder_officer_id → unit_id` transitive and put the table in 2NF only.
That FD **does not hold over time**: an officer's posting changes (transfers between stations are
routine), and the custody record must preserve *where the item was at that moment*, not where the
officer is posted today. Two custody rows with the same `holder_officer_id` can legitimately carry
different `unit_id`s (e.g. a head constable who drives items for the CEN station this month and is
posted to the malkhana next month). Hence the only FD with `unit_id` on the right is `custody_id → unit_id`, the
determinant is a key, and the table is in BCNF. Deriving the unit from `officer.unit_id` instead would
silently rewrite history whenever an officer is transferred — exactly what a chain of custody forbids.

## 6. Lossless-join check of the decomposition

Decomposition of REGISTER into R1 `case_file`, R2 `evidence`, R3 `custody_record`, R4 `officer`,
R5 `unit`, R6 `jurisdiction`, R7 `case_section`, R8 `seizure_witness`. Each binary step satisfies
the lossless test **R_a ∩ R_b → R_a or R_a ∩ R_b → R_b** (Heath's theorem):

| Join | Common attributes | FD used | Lossless because the common attribute is a key of … |
|---|---|---|---|
| evidence ⋈ case_file | case_id | F8 | case_file |
| case_file ⋈ unit | unit_id | F4 | unit |
| unit ⋈ jurisdiction | jurisdiction_id | F2 | jurisdiction |
| evidence ⋈ officer (seized_by) | officer_id | F6 | officer |
| custody_record ⋈ evidence | evidence_id | F9 | evidence |
| custody_record ⋈ officer (holder) | officer_id | F6 | officer |
| case_section ⋈ case_file | case_id | F8 | case_file |
| seizure_witness ⋈ evidence | evidence_id | F9 | evidence |

Chase-tableau view for the core three (R1 = case_file, R2 = evidence, R3 = custody_record): applying F8
on case_id fills R2's row with the case attributes, then F9 on evidence_id fills R3's row with the item
and case attributes → R3's row becomes all-distinguished, so the join is lossless.

**Dependency preservation.** Every FD in the minimal cover has all its attributes inside a single
table, so all FDs are checked locally by PRIMARY KEY / UNIQUE constraints — no cross-table FD needs a
join to verify. (Cross-row *business* rules such as "witness ≠ seizing officer" are not FDs; they are
enforced by triggers.)
