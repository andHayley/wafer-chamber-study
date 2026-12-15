"""Offline score and trace replay. Python 3.10+, standard library only."""
import csv
import hashlib
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

DATA = Path(__file__).resolve().parent / "data"
ARMS = ("single", "multi")
KS = (1, 3, 5, 10)


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def verify_files():
    expected = {}
    for line in (DATA / "SHA256SUMS").read_text("ascii").splitlines():
        digest, name = line.split()
        expected[name] = digest
    actual = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in DATA.glob("*.csv")}
    check(actual == expected, "CSV inventory or checksum mismatch. Preserve LF line endings.")


def read(name):
    with (DATA / (name + ".csv")).open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def load_split():
    cases = defaultdict(dict)
    seen = set()
    for r in read("split"):
        lot = r["case"]
        check(lot not in seen and lot.startswith("S" + r["seed"] + "-"), lot)
        seen.add(lot)
        labels = set(r["risk_chambers"].split())
        check(bool(labels) == bool(r["selection_event"]), lot)
        cases[r["cohort"]][lot] = labels
    sizes = {k: (len(v), sum(map(bool, v.values()))) for k, v in cases.items()}
    check(sizes == {"primary": (40, 30), "matched": (16, 12),
                    "reviewer": (18, 12), "goal": (40, 30)}, sizes)
    return cases


def card_key(c):
    """A single process term combines overlapping sensor, SPC and alarm views."""
    s = float(c["strength"]) if int(c["n_evaluable"]) else 0.0
    yields = [float(c[t + "_score"]) for t in ("concurrent", "earlier")
              if c[t + "_ok"] == "True" and c[t + "_gap"] and float(c[t + "_gap"]) > 0]
    return (bool(s > 0 and yields), s > 0, len(yields), s, max(yields, default=0.0),
            float(c["context_score"]), -int(c["gap_count"]))


def order(cards):
    best = {}
    for c in cards:
        chamber = c["chamber"]
        best[chamber] = max(best.get(chamber, ()), (card_key(c), c["id"]))
    ranked = sorted(best, key=lambda i: (best[i][0], -int(i)), reverse=True)[:10]
    return ranked, [best[i][1] for i in ranked]


def replay(truth):
    cards = defaultdict(dict)
    for c in read("cards"):
        lot, key = c["case"], c["id"]
        check(key not in cards[lot], (lot, key))
        cards[lot][key] = c
    check(set(cards) == set(truth), "Missing case cards")
    full = {}
    for ref in read("reference"):
        lot = ref["case"]
        rank, ids = order(cards[lot].values())
        check((rank, ids) == (ref["archived_fixed"].split(), ref["archived_fixed_cards"].split()), lot)
        full[lot] = rank

    traces = defaultdict(set)
    for row in read("calls"):
        if row["status"] == "ok":
            k = (row["case"], row["round"], row["arm"], row["attempt"])
            traces[k].update(row["cards"].split())
    final, limited = defaultdict(dict), defaultdict(dict)
    paired = Counter()
    usage = defaultdict(list)
    trials = read("trials")
    for t in trials:
        lot, rnd, arm = t["case"], t["round"], t["arm"]
        key = arm + "-" + rnd
        usage[arm].append(t)
        observed = traces.get((lot, rnd, arm, t["attempts"]), set())
        subset = [cards[lot][i] for i in observed]
        rule, ids = order(subset)
        check((rule, ids) == (t["archived_restricted"].split(), t["archived_restricted_cards"].split()),
              ("Retrieved ranking diverged", lot, key))
        limited[key][lot] = rule
        proposed = t["shortlist"].split()
        final[key][lot] = proposed
        if not truth[lot]:
            continue
        paired["same first"] += full[lot][:1] == rule[:1]
        paired["risk chamber retrieved"] += bool({c["chamber"] for c in subset} & truth[lot])
        a = bool(truth[lot].intersection(rule[:1]))
        b = bool(truth[lot].intersection(proposed[:1]))
        result = ("both hit" if b else ("wrong first" if proposed else "no list")) if a else (
            "agent only" if b else "both miss")
        paired[result] += 1
    check(len(trials) == 160 and set(final) == {a + "-" + r for a in ARMS for r in "12"}, "Unpaired trials")
    return full, final, limited, paired, usage


def hits(truth, ranking, k=1):
    return {lot for lot, labels in truth.items() if labels.intersection(ranking[lot][:k])}


def table(name, truth, arms):
    print(f"\n{name}  (hits / {sum(map(bool, truth.values()))} exposed, lists / {len(truth)} total)")
    print(f"{'condition':<23}   @1   @3   @5  @10  lists")
    for arm, ranks in arms.items():
        check(truth.keys() == ranks.keys(), f"Incomplete coverage for {arm}")
        counts = [len(hits(truth, ranks, k)) for k in KS]
        print(f"{arm:<23} " + "".join(f"{x:5}" for x in counts) + f"{sum(map(bool, ranks.values())):7}")


def interval(label, deltas, seed=20261211):
    """Resample simulation seeds with replacement. Retain every lot in each draw."""
    clusters = defaultdict(list)
    for lot, value in deltas.items():
        clusters[lot.split("-")[0]].append(value)
    groups = list(clusters.values())
    rng = random.Random(seed)
    estimates = []
    for _ in range(10000):
        draw = [d for _ in groups for d in rng.choice(groups)]
        estimates.append(100 * sum(draw) / len(draw))
    estimates.sort()
    low = 250 if seed == 20261211 else 249  # archived zero-based lower endpoints
    print(f"  {label}: {100*mean(deltas.values()):+.2f} pp  "
          f"[{estimates[low]:+.2f}, {estimates[9749]:+.2f}] ({len(groups)} seeds)")


def repeats(truth, full, final):
    exposed = [c for c in truth if truth[c]]
    averages = {"fixed": {lot: int(lot in hits(truth, full)) for lot in exposed}}
    print("\nRepeat agreement on exposed lots")
    for arm in ARMS:
        r1, r2 = (final[arm + "-" + n] for n in "12")
        x, y = hits(truth, r1), hits(truth, r2)
        averages[arm] = {lot: ((lot in x) + (lot in y)) / 2 for lot in exposed}
        both = [c for c in exposed if r1[c] and r2[c]]
        unchanged = sum(r1[c][0] == r2[c][0] for c in both)
        print(f"  {arm}: both hit {len(x & y)}, R1 only {len(x-y)}, R2 only {len(y-x)}, "
              f"neither {len(exposed)-len(x|y)}, same first with two lists {unchanged}/{len(both)}")
    print("\nMean Top-1 and descriptive paired 95% seed intervals")
    for arm, values in averages.items():
        print(f"  {arm}: {100*mean(values.values()):.2f}%")
    for a, b in [("fixed", "single"), ("fixed", "multi"), ARMS]:
        interval(a + " minus " + b, {c: averages[a][c] - averages[b][c] for c in exposed})


def resources(usage):
    print("\nPrimary usage including retries. USD at archived off-peak rates, not a bill.")
    for arm in ARMS:
        batch = usage[arm]
        n = len(batch)
        attempts, prompt, cached, output = (sum(int(r[f]) for r in batch)
                                            for f in ("attempts", "input", "cached", "output"))
        seconds = sorted(float(r["seconds"]) for r in batch)
        usd = ((prompt - cached) * .15 + cached * .003 + output * .60) / 1e6
        print(f"  {arm}: n={n}, attempts={attempts}, input={prompt}, cached={cached}, output={output}, "
              f"total={prompt+output}, mean={(prompt+output)/n:.2f}, total s={sum(seconds):.3f}, "
              f"mean s={mean(seconds):.3f}, p95 s={seconds[math.ceil(.95*n)-1]:.3f}, USD={usd:.4f}")


def rankings(truth, export, group):
    result = defaultdict(dict)
    for r in read(export):
        lot = r["case"]
        check(set(r["truth"].split()) == truth[lot], ("Label mismatch", lot))
        result[r[group]][lot] = r["ranking"].split()
    return result


def probes(name, arms):
    from decimal import Decimal, ROUND_HALF_UP
    rows = read(name)
    scoreable = [r for r in rows if r["reported"]]
    errors, correct = [], []
    for r in scoreable:
        value = Decimal(r["expected"])
        if r.get("field", r.get("key")).endswith("loss_gap"):
            value = value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        same = Decimal(r["reported"]) == value
        check(same == (r.get("draft_correct", r.get("correct")) == "True"), r["case"])
        (correct if same else errors).append(r)
    print(f"  {name}: {len(scoreable)}/{len(rows)} numeric readings scorable")
    for a in arms:
        print(f"  {a}: detected {sum(r[a]=='wrong' for r in errors)}/{len(errors)} errors, "
              f"flagged {sum(r[a]=='wrong' for r in correct)}/{len(correct)} correct readings")


def goal_study(truth):
    ranks = rankings(truth, "goals", "condition")
    table("Task wording and single-source ablations", truth, ranks)
    for a, b in [("risk-single", "original-single"), ("risk-multi", "original-multi"),
                 ("risk-single", "fixed"), ("risk-multi", "fixed"), ("risk-multi", "risk-single")]:
        x, y = hits(truth, ranks[a]), hits(truth, ranks[b])
        gained_no_list = sum(not ranks[b][c] for c in x - y)
        interval(a + " minus " + b, {c: (c in x) - (c in y) for c in sorted(truth) if truth[c]}, 20261213)
        print(f"    Top-1 gains={len(x-y)} (previously empty={gained_no_list}), losses={len(y-x)}")
    cache = {(r["case"], r["arm"]): r for r in read("cache")}
    print("\nTask wording usage under the separate CNY rate schedule")
    for arm in ("original-single", "original-multi", "risk-single", "risk-multi"):
        batch = [r for r in read("resources") if r["condition"] == arm]
        tokens = [int(r["tokens"]) for r in batch]
        seconds = sorted(float(r["seconds"]) for r in batch)
        check(len(batch) == len(truth), arm)
        usage = [cache[r["case"], arm] for r in batch]
        p, o, c = (sum(int(r[f]) for r in usage) for f in ("input", "output", "cached"))
        check(p + o == sum(tokens), arm)
        print(f"  {arm}: mean tokens={mean(tokens):.1f}, mean s={mean(seconds):.3f}, "
              f"p95 s={seconds[math.ceil(.95*len(batch))-1]:.3f}, cached={c/p:.1%}, "
              f"CNY={(p-.98*c+4*o)/1e6:.4f}")

    ranks = rankings(truth, "review", "stage")
    table("Review order on the same goal cohort", truth, ranks)
    for stage in ("visible_final", "blind_final"):
        act = {r["case"] for r in read("review") if r["stage"] == stage and r["action"] == "investigate"}
        pos = {c for c in truth if truth[c]}
        print(f"  {stage}: inspect on {len(act-pos)}/{len(truth)-len(pos)} controls, "
              f"{len(act & pos)}/{len(pos)} exposed, inspect AND Top-1 hit "
              f"{len(act & hits(truth, ranks[stage]))}/{len(pos)} exposed")
    probes("review-fields", ("visible", "blind"))

    lot = "S10104-L315"
    paths = read("lot-315-paths")
    check(len({r["wafer"] for r in paths}) == 25, lot)
    print(f"\n{lot}: observed route patterns (chamber at step 31, step 40, step 50)")
    print(" ", dict(Counter((r["step31"], r["step40"], r["step50"]) for r in paths)))
    for e in read("lot-315-evidence"):
        n = sum(r["step" + e["step"]] == e["chamber"] for r in paths)
        check(n == int(e["target_count"]), lot)
        print(f"  {e['arm']}: {n} wafers via chamber {e['chamber']}, alarm wafers={e['alarm_wafers']}, "
              f"loss gap={float(e['loss_gap']):.3f}")


def process_ablation(truth):
    """Retain the yield scores and tie breaks when suppressing process strength."""
    by_lot = defaultdict(list)
    for r in read("cards"):
        by_lot[r["case"]].append(r)
    masked = {lot: order([dict(r, strength=0) for r in cards])[0]
              for lot, cards in by_lot.items()}
    strongest = {}
    for lot, cards in by_lot.items():
        def process_key(c):
            return (float(c["strength"]) if int(c["n_evaluable"]) else 0., -int(c["chamber"]))
        strongest[lot] = [max(cards, key=process_key)["chamber"]]
    print("\nProcess ablation on 30 exposed lots")
    print("  Top-1 without process:", len(hits(truth, masked)))
    print("  Top-1 strongest process:", len(hits(truth, strongest)))
    check((len(hits(truth, masked)),len(hits(truth, strongest))) == (4,19), "Check ablation")
    detail = by_lot["S7106-L426"]
    for i in ["8","27"]:
        subset = [r for r in detail if r["chamber"] == i]
        best = max(subset, key=lambda c:(card_key(c), c["id"]))
        print("  S7106-L426 chamber", i, "step", best["step"], "process", best["strength"],
              "concurrent gap", round(float(best["concurrent_gap"]),3))


def main():
    verify_files()
    cohorts = load_split()
    truth = cohorts["primary"]
    full, final, restricted, paired, usage = replay(truth)
    table("Primary (Table 2)", truth, {"fixed": full, **{arm:final[arm] for arm in sorted(final, key=lambda k:(k.startswith("multi"),k))}})
    repeats(truth, full, final)
    process_ablation(truth)
    resources(usage)
    table("Fixed rule on cards from the last attempt only", truth, restricted)
    print("\nRetrieved-card Top-1 diagnostics on 120 repeated exposed slots")
    for k in ("same first", "risk chamber retrieved", "both hit", "both miss",
              "agent only", "wrong first", "no list"):
        print(f"  {k}: {paired[k]}")
    for name, data in [("matched", "same-evidence"), ("reviewer", "role-review")]:
        table(name, cohorts[name], rankings(cohorts[name], data, "arm"))
    probes("role-fields", ("self", "independent"))
    goal_study(cohorts["goal"])


if __name__ == "__main__":
    main()
