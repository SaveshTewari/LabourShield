from app.core.audit import event_hash, verify_chain


def _chain(n=3):
    evs, prev = [], None
    for i in range(n):
        ts = f"2026-12-15T08:0{i}:00+02:00"
        h = event_hash(prev, "owner", f"action{i}", "case1", ts)
        evs.append({"actor": "owner", "action": f"action{i}", "subject_id": "case1",
                    "created_at": ts, "prev_hash": prev, "hash": h})
        prev = h
    return evs


def test_chain_verifies_and_tamper_detected():
    evs = _chain()
    assert verify_chain(evs)
    evs[1] = {**evs[1], "action": "rewritten"}
    assert not verify_chain(evs)
