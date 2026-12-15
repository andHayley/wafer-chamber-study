# Which Chamber Should We Inspect First? Agents and Fixed Rules in Wafer Manufacturing

Does splitting an investigation across data, analysis and review agents improve which chamber an engineer would inspect first?

On 30 exposed lots, a fixed workflow placed a labelled chamber first on **19/30 (63.3%)**. Across two runs per lot, the single agent averaged **43.3%** and the multi-agent system **40.0%**. Their paired difference was +3.3 percentage points, with a descriptive 95% interval from −3.3 to +11.7. The ranking target is exposure to an injected defect-density risk. These data cannot establish which chamber caused an observed die to fail.

## Run offline

From this directory, use Python 3.10 or later. The replay uses only the standard library. It reads local CSVs and writes tables to standard output. No model, database, network connection or credentials are required.

```sh
python reproduce.py
```

The script checks the CSV inventory and SHA-256 hashes, recomputes the primary workflow rankings at the context-card level and checks all 40 full rankings and 160 restricted rankings against frozen references, including context tie breaks. The same command produces the paired intervals, two-run agreement, costs, secondary comparisons, review checks and the worked lot example. It exits with an error on a mismatch. Preserve LF line endings for the hashed CSVs.

The first table is Table 2 in the paper. Each row gives Top-1/3/5/10 hit counts and valid list counts. The process ablation replaces strength with zero while retaining the other ranking fields. The process-only diagnostic sorts by maximum strength, breaking ties by lower chamber ID. Table 3 appears in the task-wording section. The script never calls a model.

## How the investigation worked

The [../protocol](../protocol/) directory contains exact prompt templates, action formats, instrument definitions, field bindings and rule excerpts. See [the protocol overview](../protocol/README.md) for coverage and limits. The accompanying `environment.yml` records the client and model settings. The simulator upstream is [WaferLens](https://github.com/anson10/waferLens) (MIT). These data are synthetic. Keep the separate score labels out of system inputs in any new experiment.

## Which records count?

| Cohort | Exposed | Zero injection | Question |
| --- | ---: | ---: | --- |
| primary | 30 | 10 | How often does each method rank a risk chamber first? Is the result repeatable? |
| matched | 12 | 4 | How does the ranking change when both architectures receive common evidence? |
| reviewer | 12 | 6 | Can either reviewer correct the same draft and flag inaccurate readings? |
| goal | 30 | 10 | How do the stated objective and reviewer access to the draft affect decisions? |

There are 114 distinct simulated lots. The two goal-cohort experiments reuse 40 lots. Each lot ID encodes simulation seed and lot number. `data/split.csv` records the frozen selection order, seed, selection event, all direct-risk events, target chambers and original input digest for each lot. Labels were used for selection and scoring only.

In the primary cohort each exposed seed simulated 600 lots over 120 days with five excursions. Eight seeds (7101–7108) supplied 30 distinct selection events, capped at four per seed. Five controls came from each of two zero-excursion seeds (7199 and 7200). Some lots encountered multiple risk events. For Top-K, a hit means at least one labelled chamber appears among the first K. The denominator includes all exposed lots, including missing or rejected shortlists. Nonempty list counts include controls too. A reviewed priority list can be usable even when the causal conclusion remains unresolved.

The primary paired comparison averages both runs within each lot and then resamples whole seed clusters 10,000 times with replacement, retaining all lots in each draw. The script preserves the archived random seeds and percentile indices for the primary and goal analyses. Eight primary clusters and ten goal clusters give limited precision. Repeated investigations do not create new independent lots.

## How the diagnostic works

1. `data/cards.csv` contains the 4,810 primary context cards reduced to the rule inputs, with chamber, step, recipe and opaque evidence ID. Concurrent and earlier same-chamber comparisons count when evaluable with a positive loss gap. Parameter, SPC and derived alarm observations contribute one joint process measure.
2. The rule sorts by joint process/yield support, process support, number of positive yield comparisons, process strength, best positive comparison score, context score, then fewer evidence gaps. It keeps the best context per chamber, preferring the larger evidence ID on a tie. Lower chamber number breaks remaining chamber ties. The script checks results against `reference.csv`.
3. `calls.csv` retains the tool name, order, attempt, status and returned card IDs. For each final attempt the replay takes the union of cards returned by successful calls and re-runs the identical rule. Frozen IDs in `trials.csv` are used only as checks. Its shortlist column is the archived review-gated agent output. Resource totals cover retries as well.
4. Across 30 exposed lots × 2 architectures × 2 rounds, restricting the rule preserved its first chamber in **120/120** slots. The rule alone hit in 26 slots. In 20 the agent chose a different first chamber, and in six no valid list reached scoring. Neither method hit in 44. These results identify where the recorded outputs diverged. They cannot tell us what the models would have done under a different prompt or without a review gate.

## Additional files and interpretation

- `same-evidence.csv`, `role-review.csv`, `goals.csv` and `review.csv` supply the archived chamber lists for rescoring. In the goal study, “original” asks about yield loss and “risk” asks for inspection priorities. The review-order study distinguishes a ranked list from the decision to act on it. “Blind” means the draft was withheld during the first judgment only.
- `role-fields.csv` and `review-fields.csv` contain reported and expected numeric values and reviewer responses. The replay checks counts exactly and loss gaps rounded to three decimals. Two missing readings in the review-order cohort are excluded. These probes assess factual consistency and do not substitute for independent expert judgment.
- `lot-315-paths.csv` and `lot-315-evidence.csv` show where co-processing limits identification. The same 12 wafers passed through chamber 3 at step 31 and chamber 20 at step 40. The two card-level loss gaps use different comparison groups.
- `resources.csv` and `cache.csv` cover the separate goal-condition runs. Costs use historical estimates per million uncached input, cached input and output tokens respectively. Primary rates are USD 0.15, 0.003 and 0.60. Goal rates are CNY 1, 0.02 and 4. Do not combine these currencies or treat estimates as invoices. Timings include recorded retries. Local fixed-workflow computation is outside the API cost comparison.
- `source-freeze.csv` identifies the historical study and simulator source files by basename and digest. Those digests and the original packet hashes document provenance. Only files distributed here can be checked by this script.

This is a **score and trace replay** built from de-identified simulation exports. It does not regenerate the factory, rerun the hosted model, or reconstruct the original report validator from raw model messages. The additional cohorts test different interventions. Their scores should not be pooled as repetitions of the primary experiment.
