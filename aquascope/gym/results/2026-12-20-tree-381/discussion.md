# Keyless plan-quality rerun for #381

This is a fresh **tree-only** run at `696759eb3f42ce032047f864dc987aa5964eb4c2`, plus an offline re-score of the two Methodologist outputs archived on 2026-09-08. No Methodologist was called. The time, tokens and estimated costs on the historical rows describe those original runs, not the rescoring.

- **Current suite:** 27 valid references, 27 unique tree runs, no errors or model tokens. 21 results have a numerical score and six refusals are pending review. [Full tree leaderboard](leaderboard-tree.md)
- **Common subset:** the three archived files agree on 25 `(case_id, repeat)` pairs, with repeat zero throughout. Only [24 of those IDs](common-case-ids.txt) exist in the current suite. The retired `flood_inundation_declined_potomac` row is excluded, not matched to the current `flood_inundation_potomac`. None of the three current-only cases (`drought_gauge_taichung` and `supply_winter_nowy_targ`) belongs in the common subset. [Common-case leaderboard](leaderboard-common.md)
- **Potomac groundwater:** the fresh tree's regional plan scores 1.00. Both stored model refusals on `gw_regional_potomac` moved from zero in the archive to pending under the current scorer with no review file. ERA5 water balance is regional context, not a measurement of the local water table. The two reasons still need individual review; neither gets an automatic point.
- **No ranking:** on the same 24 case IDs the tree has 18 judged / six pending, and each historical model has 17 judged / seven pending. The judged-only means are not a like-for-like ranking, and their full-set intervals overlap. This is a baseline for a future fresh multi-agent run, not completion of #381.

## Reproduce

Use the pinned commit above and run from the repository root with AquaScope installed. Use a new output directory; don't resume a historical run.

```sh
out=$(mktemp -d)
old=aquascope/gym/results/2026-09-08
aquascope gym plans validate
aquascope gym bench --agent tree --out "$out/plans-tree.jsonl"
aquascope gym leaderboard "$out/plans-tree.jsonl" --out "$out/leaderboard-tree.md"
for src in "$old"/plans-methodologist-*.jsonl; do
    aquascope gym plans rescore "$src" --out "$out/${src##*/}"
done
```

For the common-case table, select only rows whose `case_id` is in `common-case-ids.txt` from the fresh tree and both rescored files. Verify one row per ID, repeat zero, in each file before passing those three filtered files to `aquascope gym leaderboard`. The filter is necessary because rescoring preserves older rows whose reference no longer exists. All historical inputs are unchanged.

Python 3.12.16; AquaScope 1.6.0 from the pinned checkout. OpenAI Codex assisted with the run, checks and documentation.
