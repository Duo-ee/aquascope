# SWOT water level and area on reservoir cards

This is the lake and reservoir slice of [#788](https://github.com/Rekin226/aquascope/issues/788).
The [Hydrocron client](hydrocron-client.md) already reads PriorLake time series.
River-reach SWOT levels and the New Zealand [GEOGLOWS-to-SWORD crosswalk](swot-crosswalk.md)
are separate. Stage comparison against simulated flow is also separate.

A Global Dam Watch dam on a river trace may carry a GRanD v1.3 ID. SWOT lake
series are keyed by a 10-digit Prior Lake Database (PLD) ID. Hydrocron cannot
query by GRanD ID, so the Archive holds a reverse index.

## Index

The manual **Build SWOT lake index** workflow writes:

```text
swot/pld-grand/
  lakes.csv.gz
  manifest.json
```

`lakes.csv.gz` has one row per PLD lake: `grand_id`, `lake_id`, `lake_name`,
`ref_area_km2`. Several lakes can share one GRanD ID. The reader
`aquascope.archive.swot_lakes.lookup_pld_lakes` returns those lakes largest
reference area first and never calls Hydrocron.

The pinned input is the LakeSP Version D extract
`D3_pld_grand_map.csv` from DOI [10.5281/zenodo.23608334](https://doi.org/10.5281/zenodo.23608334)
(CC BY 4.0). That table lists 12,729 river-connected PLD lakes with a
`p_res_id`. It is not the full Prior Lake Database: disconnected PLD lakes
(type digit 2) are absent, as are GRanD reservoirs that never appeared with a
`p_res_id` in the extract. Official PLD tables remain the preferred source
when a keyless, version-pinned download is available.

Willow Flowage (GRanD 1453) maps to PLD lake `7421108633`. Hydrocron Version D
records for that lake carry `p_res_id=1453`.

## Explorer

On the River tab, **Trace to the sea**, click a named dam. If the dam has a
GRanD ID, the card looks up PLD lakes and loads the past 90 days of SWOT
water level and area for the largest lake. Every kept row shows the UTC date
and the raw lake `quality_f` (0 good, 1 suspect, 2 degraded, 3 bad). Lake
flags are not river `reach_q` flags. SWOT discharge is not shown. Area is
`area_total` in km², not reservoir storage.

Dams with no GRanD ID cannot use this lookup. A GRanD ID with no lake in the
index is reported as unmatched, not as "SWOT has no observations".
