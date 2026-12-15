"""Offline paired diagnostic. Run with Python 3.10+ and the standard library."""
import csv
import hashlib
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
ARMS = ("risk-single", "risk-multi")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(name):
    with (ROOT / (name + ".csv")).open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def verify_inputs():
    expected = {name: digest for digest, name in
                (line.split() for line in (ROOT / "SHA256SUMS").read_text("ascii").splitlines())}
    actual = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.glob("*.csv")}
    check(expected == actual, "Check CSV inventory, checksums and LF line endings.")


def strength(card):
    return float(card["strength"]) if int(card["evaluable"]) else 0.0


def move_signals_first(contexts, cards):
    # Stable partition of cited contexts. Nothing is added, dropped or replaced.
    return sorted(contexts, key=lambda e: strength(cards[e]) > 0, reverse=True)


def workflow_key(c):
    positives = [float(c[p + "_score"]) for p in ("same", "earlier")
                 if c[p + "_ok"] == "1" and float(c[p + "_gap"]) > 0]
    s = strength(c)
    return (bool(s > 0 and positives), s > 0, len(positives), s, max(positives, default=0),
            float(c["context_score"]), -int(c["gap_count"]))


def full_workflow(cards):
    best = {}
    for e, c in cards.items():
        ch = c["chamber"]
        best[ch] = max(best.get(ch, ()), (workflow_key(c), e))
    ranked = sorted(best, key=lambda ch: (best[ch][0], -int(ch)), reverse=True)
    return [best[ch][1] for ch in ranked[:10]]


def case_checks(records, cards, targets):
    readings = read("case-readings")
    for event in read("case-events"):
        lot, ch = event["lot"], event["chamber"]
        pool = cards[lot]
        check(len(pool) == 120 and full_workflow(pool) == records["fixed"][lot], lot)
        check(targets[lot] == {ch}, lot)
        lo, hi = [datetime.fromisoformat(event[f]) for f in ("start", "end")]
        rows = [r for r in readings if r["lot"] == lot]
        check(len(rows) == len({r["wafer_no"] for r in rows}), "Duplicate observation")
        for r in rows:
            enter, measured, leave = [datetime.fromisoformat(r[f])
                                      for f in ("track_in", "measured_at", "track_out")]
            check(lo <= enter <= measured <= leave < hi, "Timestamp mismatch")
            check((r["chamber"], r["parameter"]) == (ch, event["parameter"]), "Event mismatch")
        print(f"\n{lot}, chamber {ch}, {event['parameter']}, {len(rows)} target readings within "
              f"the injection interval, {sum(int(r['alarm']) for r in rows)} alarms, "
              f"median z={median(float(r['z']) for r in rows):.3f}")
        for arm in ("fixed",) + ARMS:
            ids = records[arm][lot]
            order = [pool[e]["chamber"] for e in ids]
            i = order.index(ch)
            c = pool[ids[i]]
            check(all(c["step"] == r["step"] and c["recipe"] == r["recipe"] for r in rows), lot)
            print(f"  {arm}: {' '.join(order[:6])}, target rank {i+1}, step {c['step']}, "
                  f"window {c['window_days']}, s={strength(c):.3f}, "
                  f"gaps {float(c['same_gap']):+.3f}/{float(c['earlier_gap']):+.3f}")
        for e in records["fixed"][lot][:6]:
            c = pool[e]
            joint, active, n, s = workflow_key(c)[:4]
            print(f"    Workflow chamber {c['chamber']}: joint={int(joint)}, process={int(active)}, "
                  f"positive gaps={n}, s={s:.3f}")


def main():
    verify_inputs()
    cards = defaultdict(dict)
    for c in read("cards"):
        pool = cards[c["lot"]]
        check(c["context"] not in pool, "Duplicate context")
        pool[c["context"]] = c
    records = defaultdict(dict)
    replay = defaultdict(dict)
    for row in read("lists"):
        lot, method = row["lot"], row["method"]
        ids = row["contexts"].split()
        pool = cards[lot]
        check(lot not in records[method], "Duplicate order")
        check(len({pool[e]["chamber"] for e in ids}) == len(ids) <= 10, "Invalid chamber list")
        records[method][lot] = ids
        if method in ARMS:
            replay[method][lot] = move_signals_first(ids, pool)

    # Labels are only used below, after both alternative orders have been formed.
    targets = {r["lot"]: set(r["risk_chambers"].split()) for r in read("targets")}
    check(len(targets) == 30 and all(targets.values()), "Expected 30 exposed lots")
    check(all(set(records[a]) == set(targets) for a in ("fixed",) + ARMS), "Unpaired lists")

    def hits(lists, k=3):
        return {lot for lot, ids in lists.items()
                if any(cards[lot][e]["chamber"] in targets[lot] for e in ids[:k])}

    fixed = hits(records["fixed"])
    check(len(fixed) == 26, "Workflow score mismatch")
    print("Risk-screening Top-3 hits on 30 exposed lots. Fixed workflow:", len(fixed))
    misses = []
    for arm in ARMS:
        base, new = hits(records[arm]), hits(replay[arm])
        lost = fixed - base
        misses.extend(lost)
        print(f"{arm}: {len(base)} -> {len(new)}, gained {len(new-base)}, lost {len(base-new)}")
        print("  Gains:", *sorted(new-base))
        print("  Workflow-only before replay:", *sorted(lost))
        print("  Agent-only before replay:", *sorted(base-fixed))
        for k in (1, 3, 5, 10):
            print(f"  Top-{k}: {len(hits(records[arm], k))} -> {len(hits(replay[arm], k))}")
        check((len(base), len(new), len(new-base), len(base-new)) == (23, 27, 4, 0), arm)
        check(lost <= new, "Some workflow-only hits were not recovered")
    print("Workflow-only paired differences:", len(misses), "across", len(set(misses)), "lots")
    check((len(misses), len(set(misses))) == (7, 4), "Pair count mismatch")
    case_checks(records, cards, targets)


if __name__ == "__main__":
    main()
