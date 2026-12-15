# Investigation protocol

This supplement documents the decision rules and model instructions in the course study. It contains static text and JSON only. It does not run models, regenerate the factory, or include case-specific conversations.

| Cohort | Lots | What varied | Files to read |
| --- | ---: | --- | --- |
| A. Repeated investigation | 40 | One investigator or three roles, two runs per arm and lot | autonomous-prompts.json, autonomous-schema.txt |
| B. Evidence access | 16 | Autonomous retrieval or a common complete table, crossed with one or several roles | Both prompt files |
| C. Shared draft | 18 | Self-review or independent review of the same draft | table-prompts.json, table-schema.txt |
| D. Objective and review order | 40 | Two task wordings in autonomous investigations. A separate comparison changes when reviewers see the draft | Both prompt files |

The two comparisons in D use the same lots. Each total counts a lot once regardless of the number of runs, roles or reviews. The letter B inside the original task object denotes the investigation task type for every cohort.

## Autonomous investigation

Use the actor for the current phase and arm in place of {actor} in the system template. Append the conditional string exactly as supplied during analysis and verification. Whitespace in the JSON strings is intentional. Each user turn supplies the current task, visible evidence, notes, remaining budget, execution state and permitted action examples. The schema excerpts show how these fields change by phase. The objective strings are verbatim. The risk condition changes only the objective field in the initial task. The common system prompt still mentions a yield or process anomaly.

One investigator uses the same actor label throughout. Under role separation, a deterministic scheduler changes the actor label and passes shared state. The data role collects results, analysis proposes a list, and verification can request further evidence, challenge the draft, accept a priority order or report that the evidence cannot separate candidates. A triage list can be accepted even when the physical cause remains unresolved. A provisional list without an accepted comparison does not count as delivered.

The requested model was deepseek-flash with temperature zero, thinking disabled, JSON output and at most 3,000 output tokens per decision. The scheduler checks total tokens before starting another decision, so the final decision can take an attempt over 700,000 tokens. The 48 decisions and 24 tool calls are shared across roles within each autonomous attempt. A retry starts a new attempt. Neither repeated runs nor role separation imply equal realized costs.

## Common evidence and review prompts

The table conditions use the same generation settings. In table-prompts.json, {table} is the canonical compact JSON defined in table-schema.txt. The raw placeholders in B and C denote the preceding unmodified text. D serializes the draft and each arm's own preliminary assessment with the same canonical JSON encoding as the table. The hidden-draft reviewer sees only the table on the first pass. Both final reviewers see the table, the original draft and their own preliminary assessment. The review task separates an ordered list from a recommendation to investigate, defer or remain uncertain.

## Reading the fixed comparator

Start with evidence.txt for wafer-level loss, the two comparisons, source deduplication and the direct comparison criteria. The three detail tools return the same bundle of context facts for the requested chambers. The parameter, monitoring and derived alarm views therefore cannot be counted as three independent signals. The initial yield-only list differs from the exhaustive reference in fixed-rule.txt. The latter reads every eligible chamber, keeps its best context, then sorts the chambers by the specified tuple and tie breaks. Its ordering is never supplied as an agent answer.

## Provenance and scope

The JSON prompt strings were assembled from the frozen study source, including the string substitutions made before inference. The shared-draft system strings matched the archived prompt hashes in all 54 stage records. The action templates in the text files preserve the original placeholders. No case values or model outputs were copied. Text files are selected excerpts of student study code with inclusive source line numbers. They omit execution and model transport. The evidence excerpt starts with test, route and precomputed process observations. It does not implement the underlying simulator or the control-chart engine.

provenance.json identifies each original file by study-relative name and SHA-256 of the original bytes, with the freeze manifests used for verification. Excerpts and JSON use UTF-8 with LF line endings. The artifact hashes cover every other file in this folder. Historical directory names identify sources only.
