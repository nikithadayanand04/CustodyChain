"""Database theory engines for the DBMS Laboratory (pure Python, no shortcuts):

* functional dependencies — attribute closure, minimal cover, candidate keys, prime attributes,
  1NF/2NF/3NF/BCNF test with the violating dependency, 3NF synthesis, BCNF decomposition,
  lossless-join test (chase) and dependency preservation;
* schedules — conflict pairs, precedence graph, cycle detection, equivalent serial order,
  recoverability, and a strict-2PL lock-manager simulation (grants, waits, deadlock);
* the relational-algebra query catalogue (RA expression + SQL, executed live on the views).
"""
import itertools
import re

# ======================================================================
# Functional dependencies
# ======================================================================
MAX_ATTRS = 18


class TheoryError(ValueError):
    pass


def _attrs(text):
    return [a.strip() for a in re.split(r"[,\s]+", text or "") if a.strip()]


def parse(attr_text, fd_text):
    attrs = _attrs(attr_text)
    if not attrs:
        raise TheoryError("List the attributes of the relation, separated by commas.")
    if len(set(attrs)) != len(attrs):
        raise TheoryError("An attribute is listed twice.")
    if len(attrs) > MAX_ATTRS:
        raise TheoryError(f"At most {MAX_ATTRS} attributes, please (the key search is exponential).")
    fds = []
    for n, line in enumerate((fd_text or "").splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        m = re.match(r"^(.*?)(?:->|→)(.*)$", line)
        if not m:
            raise TheoryError(f"Line {n}: write a dependency as  A, B -> C, D")
        lhs, rhs = _attrs(m.group(1)), _attrs(m.group(2))
        unknown = [a for a in lhs + rhs if a not in attrs]
        if unknown:
            raise TheoryError(f"Line {n}: {', '.join(unknown)} is not an attribute of the relation.")
        if not lhs or not rhs:
            raise TheoryError(f"Line {n}: both sides need at least one attribute.")
        fds.append((frozenset(lhs), frozenset(rhs)))
    return attrs, fds


def closure(x, fds):
    res, changed = set(x), True
    while changed:
        changed = False
        for lhs, rhs in fds:
            if lhs <= res and not rhs <= res:
                res |= rhs
                changed = True
    return frozenset(res)


def closure_steps(x, fds, order=None):
    """Closure with the order in which each FD fired (shown to the student)."""
    res, steps, changed = set(x), [], True
    while changed:
        changed = False
        for lhs, rhs in fds:
            if lhs <= res and not rhs <= res:
                steps.append({"fd": fmt_fd((lhs, rhs), order), "adds": sorted(rhs - res, key=lambda a: order.index(a) if order else 0)})
                res |= rhs
                changed = True
    return frozenset(res), steps


def minimal_cover(fds):
    f = [(lhs, frozenset([a])) for lhs, rhs in fds for a in rhs if a not in lhs]   # singleton RHS, drop trivial
    f = list(dict.fromkeys(f))
    out = []
    for lhs, rhs in f:                                   # remove extraneous LHS attributes
        lhs = set(lhs)
        for a in sorted(lhs):
            if len(lhs) > 1 and rhs <= closure(lhs - {a}, f):
                lhs.discard(a)
        out.append((frozenset(lhs), rhs))
    out = list(dict.fromkeys(out))
    i = 0
    while i < len(out):                                  # remove redundant FDs
        rest = out[:i] + out[i + 1:]
        if out[i][1] <= closure(out[i][0], rest):
            out = rest
        else:
            i += 1
    return out


def candidate_keys(attrs, fds):
    universe = frozenset(attrs)
    rhs_all = set().union(*(r for _, r in fds)) if fds else set()
    lhs_all = set().union(*(l for l, _ in fds)) if fds else set()
    core = frozenset(a for a in attrs if a not in rhs_all)           # never determined → in every key
    if closure(core, fds) == universe:
        return [core]
    middle = [a for a in attrs if a in lhs_all and a in rhs_all and a not in core]
    keys = []
    for k in range(1, len(middle) + 1):
        for combo in itertools.combinations(middle, k):
            cand = core | frozenset(combo)
            if any(key <= cand for key in keys):
                continue
            if closure(cand, fds) == universe:
                keys.append(cand)
        if len(keys) > 40:
            break
    return keys


def fmt_set(s, order=None):
    s = list(s)
    if order:
        s.sort(key=lambda a: order.index(a) if a in order else 999)
    else:
        s.sort()
    return ", ".join(s)


def fmt_fd(fd, order=None):
    return f"{fmt_set(fd[0], order)} → {fmt_set(fd[1], order)}"


def _violation(rel, fds, exhaustive=10):
    """A BCNF violation X → (X⁺ ∩ rel) − X on sub-relation `rel`, or None.
    Tests the left sides of the given FDs that fit inside rel first (where violations almost
    always are), then — for small sub-relations — every subset, so projected FDs are not missed."""
    rel = frozenset(rel)
    cands = [l for l, _ in fds if l <= rel]
    if len(rel) <= exhaustive:
        cands += [frozenset(c) for k in range(1, len(rel)) for c in itertools.combinations(sorted(rel), k)]
    for x in cands:
        y = closure(x, fds) & rel
        if y != x and y != rel:
            return x, y
    return None


def normal_form(attrs, fds, keys=None):
    keys = keys or candidate_keys(attrs, fds)
    prime = frozenset().union(*keys) if keys else frozenset()
    cover = minimal_cover(fds)
    universe = frozenset(attrs)
    is_super = lambda x: closure(x, fds) >= universe  # noqa: E731
    partial, transitive, bcnf = [], [], []
    for key in keys:                                     # 2NF: non-prime attribute depends on PART of a key
        for k in range(1, len(key)):
            for sub in itertools.combinations(sorted(key), k):
                sub = frozenset(sub)
                np_ = (closure(sub, fds) - sub) - prime
                for a in sub:                    # report only what this exact subset adds (minimal LHS)
                    np_ -= closure(sub - {a}, fds)
                if np_:
                    o = lambda xs: sorted(xs, key=attrs.index)  # noqa: E731
                    partial.append({"lhs": o(sub), "rhs": o(np_), "key": o(key)})
    seen = set()
    partial = [p for p in partial if not (tuple(p["lhs"]), tuple(p["rhs"])) in seen and not seen.add((tuple(p["lhs"]), tuple(p["rhs"])))]
    grouped = {}
    for lhs, rhs in cover:                               # one line per determinant: X → all it determines
        if not is_super(lhs):
            grouped.setdefault(lhs, set()).update(rhs)
    for lhs, rhs in grouped.items():
        rhs = frozenset(rhs)
        bcnf.append({"fd": fmt_fd((lhs, rhs), attrs), "why": f"{fmt_set(lhs, attrs)} is not a superkey"})
        np_ = rhs - prime
        if np_:
            transitive.append({"fd": fmt_fd((lhs, np_), attrs),
                               "why": f"{fmt_set(np_, attrs)} {'is' if len(np_) == 1 else 'are'} non-prime and "
                                      f"{fmt_set(lhs, attrs)} is not a superkey"})
    nf = "BCNF" if not bcnf else ("3NF" if not transitive else ("2NF" if not partial else "1NF"))
    return {"nf": nf, "prime": [a for a in attrs if a in prime], "non_prime": [a for a in attrs if a not in prime],
            "partial": partial, "transitive": transitive, "bcnf": bcnf}


def synthesis_3nf(attrs, fds, keys):
    cover = minimal_cover(fds)
    groups = {}
    for lhs, rhs in cover:
        groups.setdefault(lhs, set()).update(rhs)
    rels = [frozenset(l | r) for l, r in groups.items()]
    rels = [r for r in rels if not any(r < o for o in rels)]
    rels = list(dict.fromkeys(rels))
    if keys and not any(k <= r for r in rels for k in keys):
        rels.append(keys[0])
    return [sorted(r, key=attrs.index) for r in rels]


def decompose_bcnf(attrs, fds, limit=MAX_ATTRS):
    if len(attrs) > limit:
        return None
    todo, done, steps = [frozenset(attrs)], [], []
    while todo:
        r = todo.pop(0)
        viol = _violation(r, fds)
        if not viol:
            done.append(r)
            continue
        r1, r2 = viol[1], (r - viol[1]) | viol[0]
        steps.append({"split": sorted(r, key=attrs.index), "on": fmt_fd((viol[0], viol[1] - viol[0]), attrs),
                      "into": [sorted(r1, key=attrs.index), sorted(r2, key=attrs.index)]})
        todo += [r1, r2]
    return {"relations": [sorted(r, key=attrs.index) for r in done], "steps": steps}


def lossless(attrs, fds, rels):
    """Chase test: a row of all-distinguished symbols appears ⇔ the decomposition is lossless."""
    rows = [{a: ("a" if a in r else f"b{i}") for a in attrs} for i, r in enumerate(rels)]
    changed = True
    while changed:
        changed = False
        for lhs, rhs in fds:
            groups = {}
            for row in rows:
                groups.setdefault(tuple(row[a] for a in sorted(lhs)), []).append(row)
            for grp in groups.values():
                if len(grp) < 2:
                    continue
                for a in rhs:
                    vals = {row[a] for row in grp}
                    if len(vals) > 1:
                        v = "a" if "a" in vals else sorted(vals)[0]
                        for row in grp:
                            if row[a] != v:
                                row[a] = v
                                changed = True
        if any(all(v == "a" for v in row.values()) for row in rows):
            return True
    return any(all(v == "a" for v in row.values()) for row in rows)


def preserved(fds, rels, order=None):
    lost = []
    for lhs, rhs in minimal_cover(fds):
        z, changed = set(lhs), True
        while changed:
            changed = False
            for r in rels:
                r = set(r)
                add = closure(z & r, fds) & r
                if not add <= z:
                    z |= add
                    changed = True
        if not rhs <= z:
            lost.append(fmt_fd((lhs, rhs), order))
    return lost


def analyse(attr_text, fd_text, closure_of=""):
    attrs, fds = parse(attr_text, fd_text)
    keys = candidate_keys(attrs, fds)
    nf = normal_form(attrs, fds, keys)
    cover = minimal_cover(fds)
    s3 = synthesis_3nf(attrs, fds, keys)
    bc = decompose_bcnf(attrs, fds)
    out = {"attrs": attrs, "fds": [fmt_fd(f, attrs) for f in fds], "keys": [fmt_set(k, attrs) for k in keys],
           "cover": [fmt_fd(f, attrs) for f in cover], **nf,
           "synthesis": {"relations": s3, "lossless": lossless(attrs, fds, s3), "lost": preserved(fds, s3, attrs)}}
    if bc:
        out["bcnf_decomp"] = {**bc, "lossless": lossless(attrs, fds, bc["relations"]),
                              "lost": preserved(fds, bc["relations"], attrs)}
    target = _attrs(closure_of)
    if target:
        bad = [a for a in target if a not in attrs]
        if bad:
            raise TheoryError(f"{', '.join(bad)} is not an attribute.")
        c, steps = closure_steps(frozenset(target), fds, attrs)
        out["closure"] = {"of": fmt_set(target, attrs), "result": fmt_set(c, attrs), "steps": steps,
                          "superkey": c == frozenset(attrs)}
    return out


# The team's worked example (DBMS_Normalisation.pdf): the 1NF REGISTER relation and FD1–FD5.
REGISTER_EXAMPLE = {
    "name": "REGISTER (1NF) — the paper seizure register",
    "attrs": "station, district, state, fir_no, case_title, lead_badge, lead_name, item_no, item_desc, "
             "evidence_type, seized_by_badge, seized_by_name, seized_at, seizure_place, sha256",
    "fds": "station -> district            # FD1\n"
           "district -> state              # FD2\n"
           "station, fir_no -> case_title, lead_badge                     # FD3\n"
           "station, fir_no, item_no -> item_desc, evidence_type, seized_by_badge, seized_at, seizure_place, sha256  # FD4\n"
           "lead_badge -> lead_name        # FD5 (badge → officer name)\n"
           "seized_by_badge -> seized_by_name   # FD5",
    "closure_of": "station, fir_no",
}
EXAMPLES = [REGISTER_EXAMPLE, {
    "name": "CUSTODY (1NF)",
    "attrs": "station, fir_no, item_no, received_at, holder_badge, holder_name, unit, purpose, released_at",
    "fds": "station, fir_no, item_no, received_at -> holder_badge, unit, purpose, released_at   # FD8\n"
           "holder_badge -> holder_name   # FD5",
    "closure_of": "holder_badge",
}, {
    "name": "Textbook: R(A,B,C,D,E)",
    "attrs": "A, B, C, D, E",
    "fds": "A -> B\nB, C -> D\nD -> A\nE -> C",
    "closure_of": "A, E",
}]


# ======================================================================
# Schedules, serializability and 2PL
# ======================================================================
_OP = re.compile(r"^(r|w|c|a)(\d+)(?:\(([A-Za-z_][A-Za-z0-9_]*)\))?$", re.I)


def parse_schedule(text):
    ops = []
    for tok in re.split(r"[\s;,]+", (text or "").strip()):
        if not tok:
            continue
        m = _OP.match(tok)
        if not m:
            raise TheoryError(f"“{tok}” is not an operation. Use r1(A), w2(B), c1 (commit) or a2 (abort).")
        kind, t, item = m.group(1).lower(), int(m.group(2)), m.group(3)
        if kind in "rw" and not item:
            raise TheoryError(f"“{tok}” needs a data item, e.g. r1(A).")
        ops.append({"i": len(ops), "kind": kind, "t": t, "item": item, "text": tok})
    if not ops:
        raise TheoryError("Type a schedule, e.g.  r1(A) w2(A) r2(B) w1(B) c1 c2")
    if len(ops) > 60:
        raise TheoryError("At most 60 operations.")
    return ops


def _cycle(nodes, edges):
    adj = {n: sorted({b for a, b in edges if a == n}) for n in nodes}
    colour, stack = {n: 0 for n in nodes}, []

    def dfs(n):
        colour[n] = 1
        stack.append(n)
        for m in adj[n]:
            if colour[m] == 1:
                return stack[stack.index(m):] + [m]
            if colour[m] == 0:
                c = dfs(m)
                if c:
                    return c
        colour[n] = 2
        stack.pop()
        return None

    for n in nodes:
        if colour[n] == 0:
            c = dfs(n)
            if c:
                return c
    return None


def _topo(nodes, edges):
    indeg = {n: 0 for n in nodes}
    for _, b in edges:
        indeg[b] += 1
    order, ready = [], sorted(n for n in nodes if indeg[n] == 0)
    while ready:
        n = ready.pop(0)
        order.append(n)
        for a, b in sorted(edges):
            if a == n:
                indeg[b] -= 1
                if indeg[b] == 0:
                    ready.append(b)
                    ready.sort()
    return order


def serializability(ops):
    txns = sorted({o["t"] for o in ops})
    conflicts, edges = [], set()
    for i, p in enumerate(ops):
        for q in ops[i + 1:]:
            if p["t"] != q["t"] and p["item"] and p["item"] == q["item"] and "w" in (p["kind"], q["kind"]):
                conflicts.append({"first": p["text"], "second": q["text"], "type": (p["kind"] + q["kind"]).upper(),
                                  "edge": f"T{p['t']} → T{q['t']}"})
                edges.add((p["t"], q["t"]))
    cyc = _cycle(txns, edges)
    return {"transactions": txns, "conflicts": conflicts, "edges": sorted(edges),
            "cycle": cyc, "serializable": cyc is None,
            "serial_order": None if cyc else _topo(txns, edges)}


def recoverability(ops):
    end = {}
    for o in ops:
        if o["kind"] in "ca":
            end[o["t"]] = (o["i"], o["kind"])
    last_writer, reads_from, dirty = {}, [], []
    for o in ops:
        if o["kind"] == "w":
            last_writer[o["item"]] = o
        elif o["kind"] == "r" and o["item"] in last_writer and last_writer[o["item"]]["t"] != o["t"]:
            w = last_writer[o["item"]]
            committed = w["t"] in end and end[w["t"]][0] < o["i"] and end[w["t"]][1] == "c"
            reads_from.append({"reader": o["t"], "writer": w["t"], "item": o["item"], "committed_before": committed})
    recoverable = all(
        (rf["writer"] in end and end[rf["writer"]][1] == "c" and
         (rf["reader"] not in end or end[rf["writer"]][0] < end[rf["reader"]][0])) or rf["reader"] not in end
        for rf in reads_from)
    aca = all(rf["committed_before"] for rf in reads_from)
    return {"reads_from": reads_from, "recoverable": recoverable, "cascadeless": aca}


def simulate_2pl(ops):
    """Strict 2PL: S lock to read, X lock to write, all locks released at commit/abort.
    Ops are attempted in schedule order; a blocked transaction waits (its later ops queue
    behind it). A wait-for cycle is a deadlock: the youngest transaction is aborted."""
    pending = {t: [o for o in ops if o["t"] == t] for t in sorted({o["t"] for o in ops})}
    order = [o["i"] for o in ops]
    locks, events, waits, aborted, finished = {}, [], {}, set(), set()

    def compatible(t, item, mode):
        held = locks.get(item, {})
        others = {k: v for k, v in held.items() if k != t}
        return not others if mode == "X" else all(v == "S" for v in others.values())

    def release(t, why):
        freed = [i for i, h in locks.items() if t in h]
        for i in freed:
            locks[i].pop(t)
        events.append({"t": t, "kind": why, "text": f"T{t} {why.lower()}s — releases {', '.join(freed) or 'no locks'}"})

    step = 0
    while any(pending.values()) and step < 500:
        step += 1
        progressed = False
        for idx in order:
            op = next((o for o in ops if o["i"] == idx), None)
            t = op["t"]
            if t in aborted or t in finished or not pending[t] or pending[t][0]["i"] != idx:
                continue
            if op["kind"] in "ca" or op is None:
                release(t, "COMMIT" if op["kind"] == "c" else "ABORT")
                pending[t].pop(0)
                finished.add(t)
                waits.pop(t, None)
                progressed = True
                continue
            mode = "X" if op["kind"] == "w" else "S"
            if compatible(t, op["item"], mode):
                cur = locks.setdefault(op["item"], {}).get(t)
                if cur != "X" and cur != mode:
                    locks[op["item"]][t] = mode
                    events.append({"t": t, "kind": "LOCK", "text": f"T{t} gets {mode}-lock on {op['item']}"
                                   + (" (upgrade)" if cur == "S" else "")})
                events.append({"t": t, "kind": "OP", "text": f"{op['text']} executes"})
                pending[t].pop(0)
                waits.pop(t, None)
                if not pending[t]:             # no explicit commit: commit at the end (strict 2PL)
                    release(t, "COMMIT")
                    finished.add(t)
                progressed = True
            else:
                holders = sorted(k for k in locks[op["item"]] if k != t)
                if waits.get(t) != (op["i"], tuple(holders)):
                    events.append({"t": t, "kind": "WAIT", "text": f"{op['text']} WAITS — {op['item']} is locked by "
                                   + ", ".join(f"T{h}" for h in holders)})
                waits[t] = (op["i"], tuple(holders))
        if not progressed:
            edges = {(w, h) for w, (_, hs) in waits.items() for h in hs}
            cyc = _cycle(sorted({a for e in edges for a in e}), edges)
            victim = max(cyc[:-1]) if cyc else max(waits)
            events.append({"t": victim, "kind": "DEADLOCK",
                           "text": "Deadlock: " + " → ".join(f"T{c}" for c in (cyc or [victim]))
                                   + f" waits in a cycle. T{victim} (youngest) is aborted."})
            aborted.add(victim)
            pending[victim] = []
            waits.pop(victim, None)
            release(victim, "ABORT")
    return {"events": events, "aborted": sorted(aborted),
            "serial_effect": [e["t"] for e in events if e["kind"] == "COMMIT"]}


SCHEDULE_EXAMPLES = [
    ("Two officers update one custody row (lost update)", "r1(EV) r2(EV) w1(EV) w2(EV) c1 c2"),
    ("Conflict-serializable interleaving", "r1(A) w1(A) r2(A) r1(B) w1(B) w2(A) r2(B) w2(B) c1 c2"),
    ("Deadlock under 2PL", "r1(A) r2(B) w1(B) w2(A) c1 c2"),
    ("Dirty read (not recoverable)", "w1(A) r2(A) w2(B) c2 a1"),
]


def analyse_schedule(text):
    ops = parse_schedule(text)
    return {"ops": [{k: o[k] for k in ("i", "t", "kind", "item", "text")} for o in ops],
            **serializability(ops), "recovery": recoverability(ops), "twopl": simulate_2pl(ops)}


# ======================================================================
# Relational algebra ↔ SQL (run live on the views, filtered by row-level access)
# ======================================================================
ACCESS = "JOIN v_case_access x ON x.case_id = {c} AND x.officer_id = %(me)s"
# Five simple queries for the Lab: (slug, title, unit, relational algebra, SQL that runs, question, SQL shown).
# The SQL that runs adds the row-level access join (you only see your own cases); the SQL shown is the plain form.
QUERIES = [
    ("select", "SELECT … WHERE", "Unit II", "π fir_no, title ( σ status = 'OPEN' (Cases) )",
     "SELECT c.fir_no, c.title, c.lead_name FROM v_cases c " + ACCESS.format(c="c.case_id") +
     " WHERE c.status = 'OPEN' ORDER BY c.fir_no",
     "Which cases are still open?",
     "SELECT fir_no, title, lead_name\nFROM   v_cases\nWHERE  status = 'OPEN';"),
    ("join", "JOIN", "Unit II", "Evidence ⨝ Custody  (current holder only)",
     "SELECT e.evidence_id, e.title, ch.holder_name, ch.unit_name FROM v_evidence_overview e "
     "JOIN v_chain ch ON ch.evidence_id = e.evidence_id AND ch.released_at IS NULL " + ACCESS.format(c="e.case_id") +
     " ORDER BY e.evidence_id",
     "Who is holding each evidence item right now?",
     "SELECT e.evidence_id, e.title, ch.holder_name, ch.unit_name\nFROM   v_evidence_overview e\nJOIN   v_chain ch ON ch.evidence_id = e.evidence_id\nWHERE  ch.released_at IS NULL;   -- not yet handed over"),
    ("group", "GROUP BY + COUNT", "Unit III", "γ unit_name; COUNT(*) ( Custody )",
     "SELECT ch.unit_name, COUNT(*) AS items_held FROM v_chain ch JOIN v_evidence_overview e ON e.evidence_id = "
     "ch.evidence_id " + ACCESS.format(c="e.case_id") + " WHERE ch.released_at IS NULL GROUP BY ch.unit_name "
     "ORDER BY items_held DESC",
     "How many items is each unit holding?",
     "SELECT unit_name, COUNT(*) AS items_held\nFROM   v_chain\nWHERE  released_at IS NULL\nGROUP  BY unit_name\nORDER  BY items_held DESC;"),
    ("nested", "Subquery", "Unit III", "Items held longer than the average",
     "SELECT ch.evidence_id, ch.holder_name, TIMESTAMPDIFF(HOUR, ch.received_at, IFNULL(ch.released_at, NOW())) AS hours "
     "FROM v_chain ch JOIN v_evidence_overview e ON e.evidence_id = ch.evidence_id " + ACCESS.format(c="e.case_id") +
     " WHERE TIMESTAMPDIFF(HOUR, ch.received_at, IFNULL(ch.released_at, NOW())) > (SELECT AVG(TIMESTAMPDIFF("
     "HOUR, c2.received_at, IFNULL(c2.released_at, NOW()))) FROM v_chain c2) ORDER BY hours DESC",
     "Which hand-overs lasted longer than the average?",
     "SELECT evidence_id, holder_name,\n       TIMESTAMPDIFF(HOUR, received_at, IFNULL(released_at, NOW())) AS hours\nFROM   v_chain\nWHERE  TIMESTAMPDIFF(HOUR, received_at, IFNULL(released_at, NOW()))\n       > (SELECT AVG(TIMESTAMPDIFF(HOUR, received_at, IFNULL(released_at, NOW())))\n          FROM v_chain);"),
    ("view", "VIEW", "Unit II", "A saved query used like a table",
     "SELECT c.fir_no, c.title, COUNT(e.evidence_id) AS items FROM v_cases c " + ACCESS.format(c="c.case_id") +
     " LEFT JOIN v_evidence_overview e ON e.case_id = c.case_id GROUP BY c.case_id, c.fir_no, c.title ORDER BY items DESC, c.fir_no",
     "How many evidence items does each case have? (using our views)",
     "-- v_cases and v_evidence_overview are VIEWS:\n-- saved queries that hide the joins underneath\nSELECT c.fir_no, c.title, COUNT(e.evidence_id) AS items\nFROM   v_cases c\nLEFT JOIN v_evidence_overview e ON e.case_id = c.case_id\nGROUP  BY c.fir_no, c.title;"),
]
QUERY_SLUGS = {q[0]: q for q in QUERIES}
