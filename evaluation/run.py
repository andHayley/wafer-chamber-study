"""Rebuild the paper's central results from the frozen, local scoring extracts."""
import argparse
import hashlib
import io
import json
import runpy
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from pathlib import Path
from statistics import mean

from replay import reproduce as score
from validation import validate

ROOT = Path(__file__).resolve().parent


def verify_inputs():
    """Check the raw pre-validation picks and protocol, plus both sets of CSVs."""
    score.verify_files()
    validate.verify_inputs()
    protocol = ROOT / "protocol"
    manifest = json.loads((protocol / "provenance.json").read_text(encoding="utf-8"))
    files = {protocol / name: digest for name, digest in manifest["artifact_sha256"].items()}
    files[ROOT / "raw-first.csv"] = "1547fc6891da4bbf28eaa4f19c001e7ad455170ffce4f7fcd0dad6b8dc34aeb8"
    for path, digest in files.items():
        score.check(hashlib.sha256(path.read_bytes()).hexdigest() == digest, path.name)


def counts(labels, ranks):
    score.check(labels.keys() == ranks.keys(), "Unpaired lots")
    return [len(score.hits(labels, ranks, k)) for k in score.KS]


def primary(labels):
    full, final, _, paired, usage = score.replay(labels)
    n = sum(map(bool, labels.values()))
    score.check(sum(len(v) for v in usage.values()) == 160, "Trial count")
    print("\nA. Autonomous investigation | %d exposed lots, two rounds per agent" % n)
    print(f"{'Method':<17}" + "".join(f"{'Top-'+str(k):>10}" for k in score.KS)
          + "    Mean tokens    Mean time")
    for method in ("fixed", *score.ARMS):
        orders = [full] if method == "fixed" else [final[method + "-" + i] for i in "12"]
        rates = [mean(v) / n for v in zip(*(counts(labels, order) for order in orders))]
        line = f"{method:<17}" + "".join(f"{x:>10.1%}" for x in rates)
        if method != "fixed":
            rows = usage[method]
            tokens = mean(int(r["input"]) + int(r["output"]) for r in rows)
            seconds = mean(float(r["seconds"]) for r in rows)
            line += f"{tokens:>15,.0f}{seconds:>12.2f}s"
        print(line)
    print("Resource means cover all lots and rounds, including retries.")
    print("Valid agent lists:", sum(bool(r["shortlist"]) for r in score.read("trials")), "/ 160")

    # Check the first risk position directly in the agent list. One exposed
    # lot can have multiple risk labels and can appear in four comparisons.
    positions, lots = Counter(), set()
    for orders in final.values():
        for lot in score.hits(labels, full) - score.hits(labels, orders):
            lots.add(lot)
            rank = next((i for i, ch in enumerate(orders[lot], 1) if ch in labels[lot]), None)
            if rank is None:
                positions["absent" if orders[lot] else "invalid"] += 1
            else:
                positions["2-3" if rank <= 3 else "4-10"] += 1
    print("Restricted replay / unchanged first choice:", paired["same first"], "/", 4 * n)
    rule_only = paired["wrong first"] + paired["no list"]
    print(f"Top-1 comparisons | both hit: {paired['both hit']}, rule only: {rule_only}, "
          f"agent only: {paired['agent only']}, both miss: {paired['both miss']}")
    print("Workflow-only hits by first risk position:", dict(positions), "across", len(lots), "lots")
    score.check(positions == {"2-3": 10, "4-10": 10, "invalid": 6} and len(lots) == 9,
                "First-risk position counts")
    score.check(paired["same first"] == 4 * n, "Restricted replay")

    groups = defaultdict(list)
    for card in score.read("cards"):
        groups[card["case"]].append(dict(card, strength=0))
    ablated = {case: score.order(group)[0] for case, group in groups.items()}
    print("Top-1/3 hits after suppressing process strength:", counts(labels, ablated)[:2])
    score.check(counts(labels, ablated)[:2] == [4, 9], "Ablation")


def reviews(cohorts):
    print("\nB. Same complete evidence | 12 exposed lots")
    labels = cohorts["matched"]
    matched = score.rankings(labels, "same-evidence", "arm")
    for arm in ("matched-single", "matched-multi"):
        draft = {r["case"]: r["proposal"].split()
                 for r in score.read("same-evidence") if r["arm"] == arm}
        before = score.hits(labels, draft)
        after = score.hits(labels, matched[arm])
        print(arm, "draft / final Top-1:", len(before), "/", len(after),
              "gains:", len(after - before), "losses:", len(before - after))
        score.check(before == after, "B draft comparison")

    print("\nC. Shared drafts | 12 exposed lots plus 6 controls")
    labels = cohorts["reviewer"]
    reviews = score.rankings(labels, "role-review", "arm")
    old = score.hits(labels, reviews["draft"])
    errors = [r for r in score.read("role-fields") if r["draft_correct"] == "False"]
    for arm in ("self", "independent"):
        new = score.hits(labels, reviews[arm])
        print(arm, "initial misses corrected:", len(new - old), "/", sum(map(bool, labels.values())) - len(old),
              "| transcription errors detected:", sum(r[arm] == "wrong" for r in errors), "/", len(errors))
        score.check(old == new, "C draft comparison")
    score.check(all((r["self"] == "wrong") == (r["independent"] == "wrong") for r in errors),
                "Reviewers detected different transcription errors")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true",
                        help="Also print round-level tables, bootstrap intervals, review checks and case details.")
    args = parser.parse_args()
    verify_inputs()
    cohorts = score.load_split()
    print("Frozen study: %d distinct simulated lots (%d exposed)" % (
        sum(len(v) for v in cohorts.values()), sum(bool(t) for v in cohorts.values() for t in v.values())))
    primary(cohorts["primary"])
    reviews(cohorts)
    labels = cohorts["goal"]
    print("\nD. Alternative task wording | 30 exposed lots, same labels")
    print("Method                 Top-1/3/5/10 counts")
    for arm, ranks in score.rankings(labels, "goals", "condition").items():
        if arm == "fixed" or arm.startswith(("original-", "risk-")):
            print(f"{arm:<23}", counts(labels, ranks))

    # Run every audit even when the user requests the short output.
    log = io.StringIO()
    with redirect_stdout(log):
        score.main()
        runpy.run_path(str(ROOT / "crosscheck.py"), run_name="__main__")
        validate.main()
    if args.details:
        print("\nDetailed diagnostics\n", log.getvalue(), sep="")
    print("\nAll offline checks passed. Use --details for the full audit." if not args.details
          else "\nAll offline checks passed.")


if __name__ == "__main__":
    main()
