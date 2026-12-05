# API reference

Auto-generated from the AquaScope source. Every public function, class, and method appears below, with its docstring rendered in NumPy style.

If you're looking for a guided introduction, start with [Getting started](getting_started.md) or [Features](features.md). This page is the exhaustive reference.

---

## High-level API

The most common entry points live in `aquascope.api`:

::: aquascope.api
    options:
      show_root_heading: true
      show_source: true
      members_order: source
      separate_signature: true
      docstring_section_style: table

---

## Data collectors

38 unified collectors. Every collector returns records in the same Pydantic schema.

::: aquascope.collectors
    options:
      show_root_heading: true
      show_source: false
      members_order: source
      filters: ["!^_"]

---

## AI engine: methodology recommender

::: aquascope.ai_engine
    options:
      show_root_heading: true
      show_source: false
      members_order: source
      filters: ["!^_"]

---

## Hydrological analysis

Flood-frequency analysis, baseflow separation, rating curves, signatures.

::: aquascope.hydrology
    options:
      show_root_heading: true
      show_source: false
      members_order: source
      filters: ["!^_"]

---

## Daily rainfall-runoff simulation

`GR6J` accepts daily precipitation and potential evapotranspiration in mm/day.
Both inputs must be non-empty pandas Series with the same consecutive daily
DatetimeIndex and finite, non-negative values.

```python
import pandas as pd

from aquascope.models.rainfall_runoff import GR6J

dates = pd.date_range("2024-01-01", periods=365, freq="D")
precip = pd.Series([8.0, 0.0, 0.0, 2.0, 0.0] * 73, index=dates)
pet = pd.Series(1.5, index=dates)
model = GR6J(x1=242.257, x2=0.637, x3=53.517, x4=2.218, x5=0.424, x6=4.759)
result = model.simulate(precip, pet)
daily_flow = result.streamflow  # mm/day
```

This example uses synthetic forcing. Parameters need calibration and independent
validation before interpreting a real catchment's discharge.

Each `simulate()` call starts afresh: the production store contains 30% of X1,
the routing store contains 50% of X3, the exponential store is zero and the two
unit hydrographs are empty. Include any spin-up days in the input and exclude
them from evaluation yourself. The result contains every supplied day.

`production_store`, `routing_store` and `exponential_store` are end-of-day levels
in mm. Negative exponential storage is part of the model. `potential_exchange`
is the signed exchange before clipping losses in the nonlinear routing and
direct branches. `actual_exchange` sums the realized exchanges in those two
branches and the unrestricted exchange in the exponential branch. Both exchange
series are in mm/day; they are positive for a catchment gain and negative for a
loss. X1, X3, X4 and X6 must be positive; all six parameters must be finite. X6 is
an exponential-store depletion coefficient in mm.

The simulator follows the daily model of
[Pushpalatha et al. (2011)](https://doi.org/10.1016/j.jhydrol.2011.09.034).
The independent comparison uses the versioned
[airGR 1.7.9 GR6J implementation](https://github.com/cran/airGR/blob/1.7.9/src/frun_GR6J.f90).
Agreement with a numerical reference checks implementation consistency; it does
not establish fit to observed catchment flows.

::: aquascope.models.rainfall_runoff.GR6J

::: aquascope.models.rainfall_runoff.GR6JResult

### Calibrating the GR family

`calibrate()` selects `model="gr4j"` by default. Choose `"gr5j"` or `"gr6j"`
to fit the five- or six-parameter simulator with the same NSE, KGE or log-NSE
objectives. The model argument is keyword-only; existing positional calls keep
their GR4J behavior.

```python
from aquascope.models.rainfall_runoff import calibrate

# observed_flow is a daily Series in mm/day, on the same dates as precip and pet.
fit = calibrate(
    precip, pet, observed_flow, model="gr6j", objective="log_nse",
    warmup_days=30, seed=42,
)
fitted_model = GR6J(**{name.lower(): value for name, value in fit.params.items()})
```

Supply forcing that includes both spin-up and evaluation days. Spin-up days are
simulated and returned but excluded from the objective; the input must leave
evaluation days after the chosen spin-up. Missing observations, including pandas
nullable values, are excluded in pairs for all three models. Forcing must remain
finite, non-negative and consecutive. Both `calibrate()` and `calibrate_snow()`
reject an undefined objective before fitting, including constant observations or
flows that become constant after the log offset. At least two finite observations
must remain after spin-up. They also reject a fitted result whose score is undefined.

Shared NSE/log-NSE return NaN for a constant observation domain. KGE also returns
NaN for a constant simulation, whose correlation is undefined. Small but
resolvable variation is retained; no approximate constant-flow tolerance is used.

GR5J/GR6J use the default search domain from
[airGR 1.7.9 CreateCalibOptions](https://github.com/cran/airGR/blob/1.7.9/R/CreateCalibOptions.R#L95-L98),
defined as `[-9.99, 9.99]` in the model's transformed parameter coordinates.
X1/X3/X6 use logarithmic coordinates, X2 uses inverse hyperbolic sine, and X4/X5
use the model-specific linear maps in the official
[GR5J](https://github.com/cran/airGR/blob/1.7.9/R/TransfoParam_GR5J.R) and
[GR6J](https://github.com/cran/airGR/blob/1.7.9/R/TransfoParam_GR6J.R) functions.
This gives physical defaults of `exp(±9.99)` for X1/X3/X6, `sinh(±9.99)` for X2,
0.5–20 days for X4, 0–1 for GR5J X5, and -1.998–1.998 for GR6J X5.

These are algorithmic search defaults, rather than recommended values for every
catchment. Override them with `param_bounds={"X1": (100, 800), ...}` in physical
units. Equal endpoints fix a parameter. The optimizer searches transformed
coordinates, while `fit.params` always contains physical values that replay
`fit.simulated`. AquaScope continues using SciPy differential evolution; it does
not reproduce airGR's Michel calibration algorithm. GR4J retains its existing
search window and coordinates.

Prepared `CemaNeige` forcing is supported with all three models: pass it in place
of `precip`, and `CTG`/`Kf` are calibrated after the selected GR parameters.
These two snow parameters retain their existing physical search bounds. Validate
a fit on independent observations before drawing conclusions about a catchment.

### Daily tables in Workbench, CLI and MCP

The `rainfall_runoff` Workbench analysis runs the same models on a local daily
table. Supply `date`, `precip` and `pet` columns, or select the columns by name.
Precipitation, PET and observed runoff must be in **mm/day**; a gauge record in
m3/s needs conversion using the catchment area first. Dates and forcing are
validated without dropping days or filling missing rainfall.

For simulation, pass a complete physical parameter set:

```bash
aquascope hydro --analysis rainfall-runoff --file daily.csv --hydro-model gr6j --params '{"X1":280,"X2":0.4,"X3":85,"X4":2.2,"X5":0.35,"X6":4.5}'
```

For calibration, add the observed runoff column and choose the fit mode instead
of passing parameters:

```bash
aquascope hydro --analysis rainfall-runoff --file daily.csv --hydro-model gr6j --calibrate --observed-column observed --objective log_nse --warmup-days 365 --maxiter 25
```

The calibration example needs more than 365 days of forcing. This offline tool
defaults to **zero** warm-up days; choose an appropriate spin-up explicitly.
Its fit scores describe the supplied record, rather than an independent
validation period. Results are JSON with the selected `hydro_model`, physical
parameters, units, flow and store trajectories, and any fit scores. Use `-o` to
write the result to a file. Omitting `--hydro-model` retains GR4J.

In Python, call `workbench.run("rainfall_runoff", frame, hydro_model="gr6j", params=physical_params)`
with your parameter dictionary, or invoke MCP's `analyse_table` with
`analysis="rainfall_runoff"` and those options in its `params` object.
`list_analyses` and `describe_methods` expose the analysis and model references.

### Catchment studies and climate projections

Setting `hydro_model` to `"gr5j"` or `"gr6j"` on `advanced.catchment_model` selects the same
model for calibration, independent split-sample validation, scenario runs,
parameter reuse and behavioural uncertainty members. The existing simple
degree-day snow store can be fitted alongside either new model; DDF/T0 belong
to that snow formulation. The CemaNeige CTG/Kf parameter set cannot be reused as
if it were a degree-day snow calibration.

Pass the returned `hydro_model` with `params` to `advanced.climate_projection`
or a later `catchment_model` call. A mismatched model/parameter set is rejected
rather than silently discarding X5/X6. Climate forcing with missing days or
non-finite values produces a structured error for the new models. MCP and the
Analyst's catchment/projection tools accept the same model selection. GR4J
remains the default for existing studies.

---

## Agricultural water management

FAO-56 Penman–Monteith, crop water requirements, soil water balance.

::: aquascope.agri
    options:
      show_root_heading: true
      show_source: false
      members_order: source
      filters: ["!^_"]

---

## Visualization

::: aquascope.viz
    options:
      show_root_heading: true
      show_source: false
      members_order: source
      filters: ["!^_"]
