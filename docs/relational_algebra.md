# Relational algebra with SQL equivalents

Notation: σ select, π project, ⋈ natural/theta join, ρ rename, ∪ ∖ ∩ set operators, ÷ division,
γ grouping/aggregation. Abbreviations: E = evidence, C = custody_record, O = officer, U = unit,
CF = case_file, CA = case_assignment, A = access_log.

## Q1 — Current holder of every item (selection + join + projection)

π_{evidence_id, full_name, unit_name} ( σ_{released_at = NULL}(C) ⋈_{C.holder_officer_id = O.officer_id} O ⋈_{C.unit_id = U.unit_id} U )

```sql
SELECT c.evidence_id, o.full_name, u.unit_name
FROM custody_record c JOIN officer o ON o.officer_id = c.holder_officer_id
JOIN unit u ON u.unit_id = c.unit_id
WHERE c.released_at IS NULL;            -- = view v_current_custody
```

## Q2 — DIVISION: officers who handled **every** physical item of case 1

Let H = π_{holder_officer_id, evidence_id}(C) (who held what) and
I = π_{evidence_id}( σ_{case_id = 1 ∧ kind = 'PHYSICAL'}(E) ) (the items of the case).

**H ÷ I** = π_{holder}(H) ∖ π_{holder}( (π_{holder}(H) × I) ∖ H )

```sql
SELECT o.officer_id, o.full_name FROM officer o
WHERE NOT EXISTS (                                   -- no item of the case …
  SELECT 1 FROM evidence e WHERE e.case_id = 1 AND e.kind = 'PHYSICAL'
  AND NOT EXISTS (                                   -- … that this officer never held
    SELECT 1 FROM custody_record c
    WHERE c.evidence_id = e.evidence_id AND c.holder_officer_id = o.officer_id));
```

Seed data answer: Insp. Arjun Hegde (seized all three items of CEN-112/2026) and HC Manjunath Gowda (stored all three in the malkhana).

## Q3 — SET DIFFERENCE: items never sent to an FSL

π_{evidence_id}(σ_{kind='PHYSICAL'}(E)) ∖ π_{evidence_id}( C ⋈_{C.unit_id = U.unit_id} σ_{unit_type = 'fsl'}(U) )

```sql
SELECT evidence_id FROM evidence WHERE kind = 'PHYSICAL'
EXCEPT                                              -- MySQL 8.0.31+; seed answer: items 2, 3, 17, 20, 22, 23, 28, 29, 33
SELECT c.evidence_id FROM custody_record c JOIN unit u ON u.unit_id = c.unit_id WHERE u.unit_type = 'fsl';

SELECT e.evidence_id FROM evidence e WHERE e.kind = 'PHYSICAL'
AND NOT EXISTS (SELECT 1 FROM custody_record c JOIN unit u ON u.unit_id = c.unit_id
                WHERE c.evidence_id = e.evidence_id AND u.unit_type = 'fsl');
```

## Q4 — UNION: everyone allowed to see case 1 (row-level security)

π_{officer_id}(σ_{case_id=1}(CA)) ∪ π_{lead_officer_id}(σ_{case_id=1}(CF)) ∪
π_{holder_officer_id}( C ⋈ σ_{case_id=1}(E) ) ∪ π_{officer_id}( σ_{role ∈ {ADMIN,AUDITOR}}(O) )

```sql
SELECT officer_id FROM v_case_access WHERE case_id = 1;   -- the view is exactly this UNION
```

## Q5 — INTERSECTION: officers who both seized an item and later analysed a derivative

π_{seized_by}(E) ∩ π_{holder_officer_id}( σ_{purpose = 'ANALYSIS'}(C) )

```sql
SELECT DISTINCT seized_by FROM evidence
WHERE seized_by IN (SELECT holder_officer_id FROM custody_record WHERE purpose = 'ANALYSIS');
-- seed answer: the two analysts — they "seize" (register) the derivatives they create and held the parents for ANALYSIS
```

## Q6 — AGGREGATION: refused attempts per officer per day, flag ≥ 3

γ_{officer_id, DATE(at); COUNT(*) → denied}( σ_{outcome = 'DENIED'}(A) )

```sql
SELECT officer_id, DATE(at) AS day, COUNT(*) AS denied, COUNT(*) >= 3 AS flagged
FROM access_log WHERE outcome = 'DENIED' GROUP BY officer_id, DATE(at);   -- = v_suspicious_access
```

## Q7 — SELF-JOIN: each custody hand-over with its predecessor (ρ renames the copy)

ρ_{P}(C) ⋈_{C.prev_custody_id = P.custody_id} C → π_{P.holder, C.holder, C.received_at}

```sql
SELECT p.holder_officer_id AS from_officer, c.holder_officer_id AS to_officer, c.received_at
FROM custody_record c JOIN custody_record p ON p.custody_id = c.prev_custody_id;
```

## Q8 — Beyond basic RA: transitive closure (recursive CTE)

Pure relational algebra cannot express the transitive closure of `parent_evidence_id`; SQL:1999
recursion can. Provenance of device #1 (= view `v_provenance`):

```sql
WITH RECURSIVE tree AS (
  SELECT evidence_id, parent_evidence_id, 0 AS depth FROM evidence WHERE evidence_id = 1
  UNION ALL
  SELECT e.evidence_id, e.parent_evidence_id, t.depth + 1 FROM evidence e JOIN tree t ON e.parent_evidence_id = t.evidence_id)
SELECT * FROM tree;
```
