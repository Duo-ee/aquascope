# Refusal scoring after #381 (2027-01-01)

A fresh keyless tree run on the current 27 cases is in this folder. The six declining cases stay decline-only: each asks for something the playbook or the catalogue cannot answer. `gw_regional_potomac` still accepts both the regional plan and a refusal whose reason holds.

Without a review file those six tree refusals stay pending, so the unreviewed mean is provisional. `reviews.json` records a valid verdict for each stored tree reason, bound to the current reference and reconnaissance. After that rescoring the tree is 1.00 on 27/27 judged cases, with refused 22% and wrong 0%.

The 2026-09-08 Methodologist files were rescored only. They are not new Sonnet or Haiku runs: this environment has no model API key. On those stored answers the Potomac groundwater refusal now scores 1.00 instead of 0.00. On the same 25 archived cases Sonnet is 0.98, Haiku 0.95 and the archived tree 0.95. That comparison is historical rescoring, not a fresh three-agent leaderboard.

Reproduce the tree run from the repository root:

```sh
aquascope gym plans validate
aquascope gym bench --agent tree --out aquascope/gym/results/2027-01-01/plans-tree.jsonl
aquascope gym plans rescore aquascope/gym/results/2027-01-01/plans-tree.jsonl \
  --out aquascope/gym/results/2027-01-01/plans-tree.jsonl \
  --reviews aquascope/gym/results/2027-01-01/reviews.json
```
