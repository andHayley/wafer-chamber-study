# Does the ordering of already retrieved evidence matter?

On the 30 exposed lots in cohort D, both agent systems recorded 23 Top-3 hits. Moving candidates with a positive process score to the front of each submitted list yielded **27/30 for each system**, with four gains and no losses apiece. The original fixed workflow scored **26/30**.

## Offline verification

Run `python validate.py` in this folder with Python 3.10+ (tested with 3.13.15). The script uses only the standard library. It verifies CSV hashes and prints paired gains, losses, Top-K results and two case audits. No network or model is needed.

- `lists.csv` contains 90 frozen orders for the workflow and the two risk-screening agent conditions. An empty order counts as a miss. The 10 controls are outside the exposed-lot denominator.
- `cards.csv` holds numeric facts for the cited context IDs. The replay retains the exact chamber, step, recipe and window used by each method. An evaluable card with strength above zero moves ahead of all other cards. Both groups preserve their original order. No candidates or alternative contexts are added. A zero ranking weight for missing data does not imply normal operation.
- `targets.csv` supplies withheld risk chambers for scoring after the orders are formed. A hit requires at least one labelled chamber in the first K positions. The workflow alone hit in three comparisons with the single agent and four with the team. These seven paired differences span four distinct lots. The team alone hit on one other lot, S10102-L266. The single agent newly hits that same lot in the replay.
- For S10102-L266 and S10105-L495 all 120 workflow cards per lot are included. The script reconstructs those two workflow orders. For other lots it scores the archived workflow list. The same-period and earlier columns give normalized loss comparisons with alternative chambers and the same chamber, respectively. Window codes 3 and 7 start two and six days before the first target step entry. Gaps are in scaled loss units, not yield percentage points.
- `case-events.csv` and `case-readings.csv` audit the injected parameter, processing times, standardized readings and archived SPC flags for these two examples. Wafer numbers are local pseudonyms. Event times are used only in this audit. Neither file enters the ordering. The flags and scores are recorded inputs, not recalculated from production history.

The extracts come from the frozen simulation, recorded candidate citations, priority lists and scoring labels. This is a **post hoc sensitivity check** on the same lots that motivated it. It cannot demonstrate improvement on unseen lots, estimate unnecessary investigations on controls or establish physical causation.
