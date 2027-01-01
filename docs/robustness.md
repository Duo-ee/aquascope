# Robustness: would another analyst reach the same verdict?

A headline such as "the 100-year flow is X" or "the trend is significant" often
depends on choices another analyst could defend. AquaScope already stores those
alternatives as data. `aquascope.robustness` re-runs the claim across them and
grades it. No model proposes the forks, and no model grades the result.

This page covers the first slice of [#786](https://github.com/Rekin226/aquascope/issues/786):
the fork table, the capped runner, and the grading rules. The claim ledger, the
specification-curve figure, the Study Desk panel and the Bench metric are still
to come.

## Forks

The table lives on the method registry as `aquascope.methods.FORKS`. The first
two methods are at-site flood frequency and Mann-Kendall trend.

| Claim | Fork | What changes |
| --- | --- | --- |
| Return level | `ffa.gev_lmoments`, `ffa.lp3`, `ffa.gev_mle` | The quoted estimator |
| Return level | `ffa.post_pettitt` | Annual peaks from a significant Pettitt change year onward, same estimator |
| Trend | `trend.hamed_rao` | Hamed-Rao Mann-Kendall, which allows for autocorrelation |
| Trend | `trend.post_pettitt` | Annual values from a significant Pettitt change year onward |

A fork that cannot run is recorded with the reason: no significant change, too
few years after the change, `pymannkendall` missing, or the run cap or time
budget already spent.

Quality-flagged days are a separate open slice (#869). Donor counts of five and
ten already appear on ungauged studies (#832). ERA5 versus gauge forcing is not
in this table yet.

## Caps

Each claim always runs the quoted baseline. Alternative runs stop at
`max_runs` (default 8) or `time_budget_s` (default 15 seconds), whichever comes
first. The result records how many alternatives ran and why the rest stopped.

## Grades

Every grade lists the finished fork runs that produced it.

**Return level.** Holds when every finished alternative stays within 10 % of the
baseline. Shifts when the size moves by more than that. Flips only when a
design threshold is given and an alternative lands on the other side of it.
Without a threshold a return level has no verdict to reverse.

**Trend.** Flips when an alternative changes significance, or the direction of a
significant trend. Shifts when the verdict holds and Sen's slope moves by more
than 25 %. Holds otherwise.

## Running it

```python
from aquascope.robustness import assess_frequency, assess_trend

frequency = assess_frequency(daily_discharge, return_period=100, estimator="gev_lmoments")
trend = assess_trend(daily_discharge)
```

The same functions sit on the workbench, so the Explorer worker and
`analyse_table` can call `robustness` on a table. The CLI is keyless:

```bash
aquascope robustness --file daily.csv --claim frequency --return-period 100
aquascope robustness --file daily.csv --claim trend
aquascope robustness --list-forks
```
