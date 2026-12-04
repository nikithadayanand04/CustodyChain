# Transactions — the transfer schedule and why it is serializable

## The transfer transaction (sp_transfer, `db/mysql/04_procedures.sql`)

Read/write operations of one transfer of item *X* from holder *A* to *B*, with *e* = the `evidence`
row and *c* = the open `custody_record` row, *n* = the new custody row:

```
T:  X_lock(e) R(e)  X_lock(c) R(c)  [check c.holder = A]  W(c.released_at)  W(n)  W(outbox)  COMMIT → unlock all
```

`SELECT … FOR UPDATE` takes the exclusive (X) lock at read time; every lock is held until COMMIT or
ROLLBACK. This is **strict two-phase locking (strict 2PL)**: a growing phase (lock *e*, then *c*), no
lock is released before the end, and all locks are released together at commit.

## A conflicting schedule without locking

Two officers' screens both show "you hold item X". T1 = A→B, T2 = A→C. Interleaving if reads were
plain (non-locking) reads:

| step | T1 | T2 |
|---|---|---|
| 1 | R(c)  holder = A ✓ | |
| 2 | | R(c)  holder = A ✓ |
| 3 | W(c.released_at) | |
| 4 | W(n₁: holder B, prev = c) | |
| 5 | COMMIT | |
| 6 | | W(c.released_at) |
| 7 | | W(n₂: holder C, prev = c) |
| 8 | | COMMIT |

**Precedence graph.** Conflicting pairs on item *c*: R₁(c) before W₂(c) → edge T1 → T2;
R₂(c) before W₁(c) → edge T2 → T1. The graph has the cycle **T1 → T2 → T1**, so the schedule is
**not conflict-serializable**: it ends with two successors of *c* (a forked chain) — a lost update.

```
   ┌────── R1(c) < W2(c) ──────┐
   ▼                            │
  T1                           T2
   │                            ▲
   └────── R2(c) < W1(c) ──────┘
```

(In this system the schema would still catch it: `uq_no_branch` on `prev_custody_id` makes step 7
fail — but the procedure is designed so that the conflict never reaches the constraint.)

## The same two transactions under strict 2PL

| step | T1 | T2 |
|---|---|---|
| 1 | X_lock(e) granted | |
| 2 | | X_lock(e) **waits** (T1 holds it) |
| 3 | X_lock(c), R(c) holder = A ✓ | |
| 4 | W(c), W(n₁), W(outbox) | |
| 5 | COMMIT → release e, c | |
| 6 | | X_lock(e) granted, X_lock(c), R(c) holder = **B** ✗ |
| 7 | | SIGNAL 'Only the current holder can transfer' → ROLLBACK |

Precedence graph: only T1 → T2. Acyclic ⇒ conflict-serializable, equivalent to the serial order
T1; T2. `demos/demo_race.py` shows exactly this: one success, one refusal, and in its second part the
`performance_schema.data_locks` rows with T2's lock request in state `WAITING`.

## Why strict 2PL guarantees conflict serializability here

1. **2PL ⇒ conflict serializability.** In any 2PL schedule, order transactions by their *lock point*
   (the moment they acquire their last lock). If Ti → Tj is an edge, Tj acquired a conflicting lock
   after Ti released it, so Ti's lock point precedes Tj's; a cycle would require a lock point to precede
   itself — impossible. Hence the precedence graph is acyclic.
2. **Strictness ⇒ recoverable, cascadeless schedules.** No transaction ever reads a custody row written
   by an uncommitted transaction, because write locks are held to commit. A refused transfer's ROLLBACK
   therefore never cascades.
3. **One serialization point per item.** Every transfer of item X locks the *same* row first (the
   parent `evidence` row), so all transfers of X are totally ordered by that lock, and transfers of
   different items do not block each other (row-level, not table-level, locking).
4. **Lock ordering avoids deadlock inside the procedure.** Every transfer locks `evidence` before
   `custody_record`, so two transfers can never hold-and-wait in opposite orders. (A deadlock is still
   possible for ad-hoc transactions that lock in opposite orders — `demos/demo_deadlock.py` shows InnoDB's
   wait-for-graph detection choosing a victim and rolling it back, error 1213.)

## Atomicity and the transactional outbox

`DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END` makes the whole transfer
all-or-nothing. The `AFTER INSERT/UPDATE` outbox triggers run inside the same transaction, so the ledger
copy of the change commits **if and only if** the change commits (no dual-write inconsistency between
MySQL and MongoDB). A refused attempt is logged by Flask in a **separate** transaction after catching
the error — a log row written inside the rolled-back transaction would disappear with it.

## Isolation level

InnoDB's default REPEATABLE READ is used. Plain `SELECT`s read a consistent snapshot (MVCC), but the
`FOR UPDATE` reads in `sp_transfer` are *locking reads* that always see the latest committed version —
this is why T2 in step 6 sees holder = B, not the stale snapshot value A.
