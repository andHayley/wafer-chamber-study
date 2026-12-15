# Reproduce the chamber investigation results

Run these commands from the repository root with Python 3.10 or later.
The replay uses only the standard library. It reads the bundled data locally and prints results to the console.

```sh
python -B evaluation/run.py
python -B evaluation/run.py --details
python -B -m unittest discover -s tests -v
```

Both commands that run the study execute the same checks. The second prints round-level counts, seed-cluster intervals, costs, factual checks, reviewer decisions, and per-lot details. No credentials or paid model calls are needed. Tested with CPython 3.13.15.

## What the replay measures

WaferLens simulated 114 distinct lots. A label marks a chamber whose fault increased the expected defect density for at least one wafer in a lot. Top-K counts a lot as a hit when at least one such chamber appears among the first K distinct chambers on a valid inspection list. An invalid or absent list counts as a miss. Only exposed lots enter this rate. Reported list delivery and average investigation costs include zero-injection lots. The risk labels do not identify the physical cause of any individual chip failure.

| Cohort | Exposed / control | What to inspect |
| --- | ---: | --- |
| A. Autonomous investigation | 30 / 10 | The fixed workflow scored 19/30 at Top-1. Two-round averages were 43.3% for one agent and 40.0% for the team. Restricting the workflow to retrieved context records left 120/120 first choices unchanged. |
| B. Common evidence | 12 / 4 | The agents received the same complete candidate table. Initial drafts already accounted for the difference in first-choice hits, 6 vs. 8. |
| C. Common drafts | 12 / 6 | Self-review and independent review each caught the same 7 of 13 transcription errors and corrected none of the 6 initial first-choice misses. |
| D. Task wording and review order | 30 / 10 | With risk screening as the objective, the three methods hit 26, 23 and 23 exposed lots at Top-3. This cohort also supported a separate experiment on when reviewers could see the draft. |

The [frozen split](replay/data/split.csv) lists the lots, seeds, selection events and scoring labels. Cohorts use distinct seeds. The 120 replay comparisons in A are repeated observations on 30 exposed lots. The two experiments in D reuse the same 40 lots. Neither design increases the number of independent lots. Use the split's risk labels only for selection and scoring, and keep them out of any new model inputs.

## Audit trail

| Code or data | Role |
| --- | --- |
| [replay/reproduce.py](replay/reproduce.py) | Verifies input checksums, reconstructs workflow rankings from 4,810 primary context records, replays successful detail queries from the last attempt, and scores archived lists in all four cohorts. [Schema and calculation details](replay/README.md). |
| [run.py](run.py) | Checks prompt and data hashes, summarizes the headline metrics and tracks which individual lots changed between initial and final lists. Runs all three underlying scripts. |
| [crosscheck.py](crosscheck.py) and [raw-first.csv](raw-first.csv) | Separate the first chamber a reviewer named, list validity, and the decision to inspect immediately. Compare the two objectives for each lot and architecture. |
| [validation/validate.py](validation/validate.py) | Replays a process-priority ordering on the same submitted lists and audits S10105-L495 and S10102-L266 against process measurements. [Scope and limitations](validation/README.md). |
| [protocol/](protocol/README.md) | Original prompt templates, action schemas, field bindings, workflow excerpts, archived source references and hashes. |
| [replay/environment.yml](replay/environment.yml) | Local Python version and historical model configuration. |

The release contains compact synthetic inputs for scoring, tool IDs, returned context IDs and archived decisions. It omits conversation text and credentials. The replay reconstructs scores without regenerating a factory, invoking a model or interpreting raw responses. The program can read full stored fields even when the original agent saw a summary. The scope check evaluates the fixed rule on retrieved records. It cannot determine which fields a model attended to.

The process-priority experiment in D reuses the same observations that motivated the change. Its 27/30 result for both architectures is an exploratory diagnostic. A separate set of lots would be needed to claim a gain on unseen faults.

Preserve LF line endings for the checksummed data and protocol files. The included Git attributes set this automatically. If a checksum fails, restore the original files before replay.
