## AquaScope Bench plan-quality leaderboard

25 cases, 75 runs, 3 agent-model pairs. Score is the mean of judged cases of the plan-quality score (weights tools 0.3, methods 0.25, gates 0.2, clean 0.15, parsimony 0.1; an error scores 0). Answers awaiting review are excluded from score means and counted separately; A * marks a provisional mean: brackets give the possible full-set mean if each pending score is between 0 and 1, with judged/total runs shown for each score. Different agents can have different case or repeat identities even when the counts match; compare only matching sets. Spread can also be provisional when reviews are pending. Solvable is the mean over the cases the reference does not decline, off-tree over the cases no single playbook branch covers; spread is the range of the per-run means when a model was played more than once; declined is the share of declining cases with a judged correct refusal; false declines are judged incorrect refusals of solvable cases; refused is the share of judged runs that declined; wrong is the share of judged non-refusals with score 0; zero plans are the same non-refusals (not all wrong plans); tools, methods and gates are the mean coverage of the reference's required tools, methods and gates; extraneous is the mean share of a plan's steps the reference does not name; forbidden is the share of plans that use a tool or method not defensible at the site; valid first try is the share of model plans the validator accepted at once; tree fallback is the share of plans that are the tree's because the model's did not pass.

| agent | model | cases (solvable + decline) | score | solvable | off-tree | spread | declined | false declines | refused | wrong | zero plans | review pending | tools | methods | gates | extraneous | forbidden | valid first try | tree fallback | tokens/case | s/case | cost USD | errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| methodologist | claude-haiku-4-5 | 25 (18 + 7) | 0.95 (25/25 judged) | 0.93 (18/18 judged) | 0.86 (3/3 judged) | - | 100 % | 0 % | 32 % | 0 % | 0 % | 0 | 100 % | 91 % | 88 % | 6 % | 12 % | 92 % | 0 % | 8,339 | 21.7 | 0.420 | 0 |
| methodologist | claude-sonnet-5 | 25 (18 + 7) | 0.98 (25/25 judged) | 0.98 (18/18 judged) | 0.95 (3/3 judged) | - | 100 % | 0 % | 32 % | 0 % | 0 % | 0 | 100 % | 98 % | 90 % | 1 % | 0 % | 96 % | 0 % | 10,151 | 24.4 | 1.017 | 0 |
| tree | none | 25 (18 + 7) | 0.95 (25/25 judged) | 0.93 (18/18 judged) | 0.70 (3/3 judged) | - | 100 % | 0 % | 28 % | 0 % | 0 % | 0 | 94 % | 94 % | 83 % | 0 % | 0 % | 100 % | 0 % | 0 | 0.0 | 0.000 | 0 |

Mean score by playbook:

| agent | model | drought_status | flood_risk | groundwater_decline | irrigation_feasibility | supply_reliability | ungauged_flow | water_quality |
|---|---|---|---|---|---|---|---|---|
| methodologist | claude-haiku-4-5 | 0.93 (4/4 judged) | 0.96 (5/5 judged) | 1.00 (3/3 judged) | 0.95 (4/4 judged) | 0.98 (3/3 judged) | 0.78 (2/2 judged) | 1.00 (4/4 judged) |
| methodologist | claude-sonnet-5 | 0.91 (4/4 judged) | 0.99 (5/5 judged) | 1.00 (3/3 judged) | 1.00 (4/4 judged) | 0.99 (3/3 judged) | 1.00 (2/2 judged) | 1.00 (4/4 judged) |
| tree | none | 0.86 (4/4 judged) | 0.92 (5/5 judged) | 1.00 (3/3 judged) | 0.94 (4/4 judged) | 1.00 (3/3 judged) | 1.00 (2/2 judged) | 1.00 (4/4 judged) |

Cost is estimated from the tokens the provider reported and a small table of list prices (aquascope.gym.bench.PRICES_USD_PER_MTOK, October 2026); prices change, cache and batch discounts are not modelled, and a model not in the table gets no estimate.
