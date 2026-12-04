"""Pure-logic engines of the DBMS Laboratory (no database needed): FDs and normal forms,
decomposition, schedules, recoverability and strict 2PL."""
import pytest

from app import dbtheory as T


def fs(s):
    return frozenset(x.strip() for x in s.split(","))


# ---------- functional dependencies ----------
def test_closure_and_keys_textbook():
    attrs, fds = T.parse("A, B, C, D, E", "A -> B\nB, C -> D\nD -> A\nE -> C")
    assert T.closure(fs("A, E"), fds) == fs("A, B, C, D, E")
    assert sorted(sorted(k) for k in T.candidate_keys(attrs, fds)) == [["A", "E"], ["B", "E"], ["D", "E"]]


def test_minimal_cover_drops_redundancy():
    _, fds = T.parse("A, B, C", "A -> B, C\nB -> C\nA, B -> C")
    cover = {(tuple(sorted(l)), tuple(sorted(r))) for l, r in T.minimal_cover(fds)}
    assert cover == {(("A",), ("B",)), (("B",), ("C",))}


@pytest.mark.parametrize("fds, nf", [
    ("A -> B, C", "BCNF"),
    ("A, B -> C\nC -> B", "3NF"),            # C → B: B is prime, C not a superkey
    ("A, B -> C\nB -> D", "1NF"),            # partial dependency on part of the key
    ("A -> B\nB -> C", "2NF"),               # transitive
])
def test_normal_form_verdicts(fds, nf):
    attrs = "A, B, C, D" if "D" in fds else "A, B, C"
    assert T.analyse(attrs, fds)["nf"] == nf


def test_register_worked_example():
    ex = T.REGISTER_EXAMPLE
    r = T.analyse(ex["attrs"], ex["fds"], ex["closure_of"])
    assert r["keys"] == ["station, fir_no, item_no"] and r["nf"] == "1NF"
    assert r["partial"] and r["transitive"]
    syn = r["synthesis"]
    assert len(syn["relations"]) == 6 and syn["lossless"] and not syn["lost"]
    assert "case_title" in r["closure"]["result"] and not r["closure"]["superkey"]


def test_bcnf_decomposition_is_lossless():
    r = T.analyse("A, B, C", "A, B -> C\nC -> B")
    assert r["bcnf_decomp"]["lossless"] and r["bcnf_decomp"]["lost"]    # BCNF may lose A,B → C — and says so


def test_lossy_decomposition_detected():
    attrs, fds = T.parse("A, B, C", "A -> B")
    assert not T.lossless(attrs, fds, [["A", "B"], ["B", "C"]])
    assert T.lossless(attrs, fds, [["A", "B"], ["A", "C"]])


def test_bad_input_is_explained():
    with pytest.raises(T.TheoryError):
        T.analyse("A, B", "A -> Z")
    with pytest.raises(T.TheoryError):
        T.analyse("A, B", "A -> B", closure_of="Q")


# ---------- schedules ----------
def test_conflict_serializable_schedule():
    r = T.analyse_schedule("r1(A) w1(A) r2(A) r1(B) w1(B) w2(A) r2(B) w2(B) c1 c2")
    assert r["serializable"] and r["serial_order"] == [1, 2]


def test_lost_update_has_cycle():
    r = T.analyse_schedule("r1(EV) r2(EV) w1(EV) w2(EV) c1 c2")
    assert not r["serializable"] and r["cycle"] and r["serial_order"] is None


def test_2pl_detects_deadlock_and_aborts_youngest():
    r = T.analyse_schedule("r1(A) r2(B) w1(B) w2(A) c1 c2")
    kinds = [e["kind"] for e in r["twopl"]["events"]]
    assert "DEADLOCK" in kinds and r["twopl"]["aborted"] == [2]


def test_dirty_read_not_recoverable():
    rec = T.analyse_schedule("w1(A) r2(A) w2(B) c2 a1")["recovery"]
    assert not rec["recoverable"] and not rec["cascadeless"]


def test_schedule_syntax_errors():
    with pytest.raises(T.TheoryError):
        T.analyse_schedule("r1 w1(A)")


def test_every_bundled_example_runs():
    for ex in T.EXAMPLES:
        T.analyse(ex["attrs"], ex["fds"], ex["closure_of"])
    for _, sched in T.SCHEDULE_EXAMPLES:
        T.analyse_schedule(sched)
