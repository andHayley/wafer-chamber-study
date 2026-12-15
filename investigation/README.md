# Chamber investigation runtime

Start at the decision point in the study. Each input is a simulated lot and the visible evidence computed up to its cutoff. A reader can run the fixed workflow on every lot, inspect tool responses and test both actor schedules locally. The companion [evaluation](../evaluation/) directory replays the historical study outcomes without calling a model.

## Offline quick start

Use Python 3.10 or newer from the repository root. This directory requires only the Python standard library. The offline checks were tested with Python 3.13.

~~~bash
python investigation/verify.py
python investigation/run.py fixed --case S10105-L495
python investigation/run.py scripted --case S10105-L495 --arm single
python investigation/run.py scripted --case S10105-L495 --arm multi
~~~

The first command checks the 114 input hashes against the archived split, reconstructs the 74 original full-table inputs for B through D, and recomputes all 114 fixed top-ten lists. It also tests tool dependencies, repeated reads, source deduplication, the poster example and model request sequencing with a local test double. The fixed workflow places chamber 27 first and chamber 17 fourth in the example.

The scripted policy exercises the two schedules with synthetic decisions and no model. It checks whether the original tool and verification interfaces work. Its priorities have no scientific interpretation. Use the [offline evaluation](../evaluation/) for the paper's actual agent results. Add `--out <new-directory>` to persist a local trace. Output directories must be new.

## Frozen inputs

[packets/manifest.json](packets/manifest.json) contains per-case hashes and experimental conditions. Each gzip file holds exactly one UTF-8 JSON document. Its SHA-256 covers the original **uncompressed** bytes. To inspect the poster example from the repository root:

~~~python
from pathlib import Path
import gzip, json

p = Path("investigation/packets/S10105-L495.json.gz")
case = json.loads(gzip.decompress(p.read_bytes()))
print(case["lot_id"], case["target_yield_percent"])
print(case["candidate_evidence"][0].keys())
~~~

| Field | Meaning |
| --- | --- |
| seed, lot_id, product_id | Simulated run, target lot and product |
| start, end, target_ids | Observation window and target wafer IDs |
| target_yield_percent, historical_baseline_yield_percent, historical_baseline_n | Target yield and the same-product historical comparison |
| candidate_evidence | One row per chamber, step, recipe and processing window, keyed by evidence_id |
| yield_evidence | Concurrent alternative chambers and that chamber's earlier period, with sample counts, normalized loss gaps and scores |
| process | Parameter families, measured time ranges, evaluability, wafer counts and derived alarm signals |
| rankings.context | Yield-only association input to the initial query. The fixed workflow ranking is computed separately. |

The generator used the [WaferLens simulator](https://github.com/anson10/waferLens) by Anson Antony S. These packets contain simulated observations and derived measurements. They contain no factory customer data, scoring labels, raw model conversations or credentials. The online runner only loads the visible packets. Labels are read by the separate scoring and regression checks. These cases were previously inspected or scored and should not be treated as a new independent test set.

This release begins with frozen, derived evidence. Regenerating the original factory databases or independently fitting the underlying control charts is outside its scope. See [evidence preparation excerpts](../evaluation/protocol/evidence.txt) for historical matching, clipping, sampling and comparison rules. The simulator and vendor code are external to this directory.

## Code map

| Source | Role |
| --- | --- |
| semidataagent/causal_agent_v3.py, component_input.py | Visible fields, six evidence queries, candidate comparison dispatch and source requirements |
| semidataagent/process_pairwise.py | Eligibility for direct contrasts and measurements of path overlap |
| semidataagent/evidence_v3.py, yield_assessment.py | Source deduplication and checks for sufficient support |
| semidataagent/process_tool_baseline.py | Exhaustive comparator, seven-part lexicographic key, one context per chamber |
| semidataagent/batch_agent.py, challenge_agent.py | Single and role-separated schedules, simultaneous independent reads, budgets, re-investigation and revision guard |
| semidataagent/challenge_review.py, evidence_binding.py | Formal challenge of the leader, rival support and limitations, binding of source IDs |
| semidataagent/model_policy.py | Model input, JSON actions and injected transport |
| matched_evidence.py, matched.py | Canonical order-neutral evidence table and matched-table report checks |
| field_binding.py, review_experiment.py | Shared-draft validation, field checks and two-pass review |
| study.py, ranking.py | Conditions, action order and the rule accepting reviewed priorities when the physical cause remains uncertain |
| run.py, scripted.py, verify.py | One-case command line, scripted test double and offline checks |

The 12 modules under semidataagent are the frozen final runtime. A through C used the same investigation logic with a different request transport. The one-case runner adapts the original local orchestration for portability. It omits machine-specific credentials, execution queues, automatic restarts and provider account monitoring. The original [protocol](../evaluation/protocol/) documents model prompts, settings and limits.

Both agents use three foundation queries (get_wafer_yield, detect_spc_anomaly and analyze_root_cause), three chamber detail views (get_equipment_data, get_excursion_history and get_yield_impact) and compare_candidates. The detail views share source observations. Parameter deviation, SPC and derived alarms contribute at most one process signal. Only like-for-like chamber pairs support direct comparisons. The fixed workflow reads the six evidence views exhaustively. The two agents choose their own detailed queries and cannot see that workflow's ordered list.

## Optional fresh inference

**These commands send simulated input and subsequent decisions to DeepSeek and can incur charges.** Provide DEEPSEEK_API_KEY through your environment only. Never include it in files, command arguments or commits. Each paid run needs an explicit --live flag and a fresh output directory. Store all generated traces outside your checkout. Use only an account you are authorized to use.

~~~bash
# A. Autonomous yield investigation, one arm and one pass.
python investigation/run.py autonomous --case S7101-L248 --arm single --live --out ../trial-a-single

# B. Matched evidence, one draft and one review.
python investigation/run.py matched --case S8111-L329 --arm multi --live --out ../trial-b-multi

# C. One draft, then self-review and independent review.
python investigation/run.py shared-draft --case S9111-L265 --live --out ../trial-c

# D. Hold the case fixed and change the task or the review order.
python investigation/run.py autonomous --case S10105-L495 --arm multi --task risk --live --out ../trial-d-risk
python investigation/run.py review-order --case S10105-L495 --live --out ../trial-d-review
~~~

For autonomous investigation the default wording is the yield objective. Switch --arm between single and multi to compare schedules. Both use deepseek-flash, temperature 0, thinking disabled, and at most 3,000 output tokens per decision. An attempt allows up to 48 decisions and 24 tool calls total across roles. The scheduler checks a 700,000-token threshold before each next decision, so the last call may cross the threshold. D alone supports the risk wording. The matched experiment uses two decisions, shared-draft uses three, and review-order uses five.

The public runner defaults to one attempt. --retry-once permits one more attempt for eligible non-transport failures in autonomous or matched mode. Each attempt receives a fresh budget. A transport error stops the command. Model access, outputs and latency can change. Fresh runs are independent of the archived per-case rankings. The original historical results include recorded retries and failed deliveries.

A valid priority list identifies chambers to inspect. Model closure as unresolved can coexist with an accepted priority list. The evaluator scores only a reviewed nonempty list. Neither the list nor the simulation label establishes the physical cause of an individual chip failure.
