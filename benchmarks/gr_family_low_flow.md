# GR-family low-flow comparison

`python -m benchmarks.gr_family_low_flow` compares GR4J, GR5J and GR6J on
one chronological train/holdout split of a supplied daily observation record.
It calls the package's existing calibration, simulation, snow and metric
functions. It does not download data or change their licences.

Supply a CSV with `date,P,E,Qmm`: daily precipitation, potential
evapotranspiration and observed runoff are all **mm/day**. Discharge in m³/s
must be converted using catchment area before use. Add `T` (mean temperature,
°C) and `--snow-bands` for CemaNeige. Dates must be consecutive, without
duplicates or missing forcing. Missing observed runoff is allowed and counted;
it never causes a forcing day to be dropped.

## Protocol

- Parameters are calibrated only on dates before `--split-date`, excluding the
  first `--warmup-days` observations from scoring. The objective is the package's
  log-NSE, with its fixed 0.000001 mm/day logarithmic offset.
- All forcing is then replayed from the same initial date with fitted
  parameters, retaining preceding snow and GR stores at the holdout boundary.
  Holdout discharge is only used to score predictions.
- CemaNeige uses the same bands and lapse/precipitation gradients for all three
  models. Mean annual snowfall is estimated from training forcing and frozen
  during holdout; it is not recomputed from the full record.
- Low-flow days have observed runoff at or below the training **post-warm-up
  20th non-exceedance percentile**. The same threshold is applied to holdout.
  This is Q20 in an ascending percentile convention, not the hydrological Q20
  exceedance-flow convention. Results include low-flow day counts, absolute
  error, signed bias and both means, plus whole-period NSE, KGE, log-NSE and
  PBIAS. Positive bias means overestimation. Undefined metrics are JSON `null`.
- Every model retains its package default physical search ranges and coordinate
  transform, recorded in the output. A fixed seed and generation limit do
  **not** mean equal function-evaluation budgets: dimensions and DE population
  sizes differ, and local polishing adds work. This compares the current
  software configuration, not model structure in isolation.

The output records input and implementation SHA-256 hashes, package versions,
dates, missing observations, search bounds, parameters and completed generations.
It is a single-basin, single-seed exploratory case. A small optimization budget,
different initial stores and parameter ranges prevent a general model ranking.
Use several independent catchments, longer searches and multiple seeds before
drawing broader conclusions; define those choices before inspecting holdout.

## Durance observational case

The real station is X0310010, La Durance at Embrun (2282.76 km²). The
[airGR 1.7.9 observation documentation](https://github.com/cran/airGR/blob/1.7.9/man/BasinObs.Rd)
attributes streamflow to EDF via Banque Hydro and forcing to Météo-France
SAFRAN. Its L0123001/L0123002/L0123003 demonstration catchments are fictional
and must not be substituted as observational evidence. The repository's
`data/camels_benchmark/daily/` series are also synthetic.

Obtain airGR 1.7.9 from its publisher and export the included station locally:

```r
stopifnot(as.character(packageVersion("airGR")) == "1.7.9")
data("X0310010", package = "airGR")
write.csv(data.frame(date = format(BasinObs$DatesR, "%Y-%m-%d", tz = "UTC"),
                     BasinObs[c("P", "T", "E", "Qmm")]),
          "durance.csv", row.names = FALSE)
BasinInfo$HypsoData[1 + c(10, 30, 50, 70, 90)]
```

The five equal-area elevation-band medians are 1386, 1869, 2170, 2406 and
2697 m; forcing reference elevation is 2170 m. This uses the package's
constant 6.5 °C/km lapse rate, not airGR's optional seasonal preprocessing.
The [airGR CemaNeige example](https://hydrogr.github.io/airGR/page_4_cemaneige_hysteresis.html)
uses calibration 2000-09-01 through 2005-08-31 and validation from
2005-09-01. Here the preceding 366 days are warm-up:

```bash
python -m benchmarks.gr_family_low_flow --input durance.csv \
  --source "airGR 1.7.9 X0310010; EDF/Banque Hydro; Meteo-France SAFRAN" \
  --start-date 1999-09-01 --end-date 2010-07-31 \
  --split-date 2005-09-01 --warmup-days 366 --maxiter 5 --seed 42 \
  --snow-bands 1386 1869 2170 2406 2697 --forcing-elevation 2170 \
  --output benchmark-output/durance-gr-family.json
```

The complete source has 4230 daily rows (1999-01-01 through 2010-07-31),
with finite P/T/E throughout. The scoring calibration segment has 1826
observed days; holdout contains 1795 forcing days and 1398 observed days.
Missing discharge is excluded from paired scores, not filled or used for fitting.
The 397 missing values are the continuous tail 2009-06-30 through 2010-07-31;
the last observed holdout discharge is therefore 2009-06-29. Each output score
records its first and last actual observed day as well as the forcing dates.

Raw station observations are not bundled with this harness. airGR's software
licence does not independently establish the rights to republish its attributed
EDF/Météo-France observations. Obtain the source data under their applicable
terms. CSV formatting can change the file hash without changing numeric values.
Recorded derived results and exact source provenance are kept separately from
raw data in `examples/gr_family_low_flow/`.
