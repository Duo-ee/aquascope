# Durance GR-family observational case

Recorded 2026-12-09 using the [offline comparison harness](../../benchmarks/gr_family_low_flow.md).
[durance.json](durance.json) is the full machine-readable result; this table is derived from it.
Raw observations are not included. [provenance.json](provenance.json) records the fixed airGR 1.7.9
source, credits and SHA-256 hashes. The source attribution is EDF/Banque Hydro for flow and
Meteo-France SAFRAN for forcing, distributed with airGR station X0310010 (Durance at Embrun).

Calibration scoring: 2000-09-01 through 2005-08-31 (1826 observed days), preceded by 366
warm-up days from 1999-09-01. Holdout forcing: 2005-09-01 through 2010-07-31 (1795 days).
The 1398 observed holdout days end on 2009-06-29; the remaining 397 days have missing flow
and do not enter any score. They retain their forcing and simulated states.

All three models fit log-NSE with seed 42 and at most five DE generations plus polishing;
CemaNeige uses the same five elevation bands, gradients and training-only snowfall climatology.
Training threshold = 0.774199653052 mm/day (20th non-exceedance percentile); 436 held-out days
are at or below it. This is the low-flow subset used for MAE and signed bias below.

| Model | Training log-NSE | Holdout log-NSE | Holdout NSE | Holdout KGE | Low-flow MAE (mm/day) | Low-flow bias (mm/day) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GR4J | 0.828766 | 0.883582 | 0.900236 | 0.805255 | 0.113814 | +0.013497 |
| GR5J | 0.805423 | 0.878063 | 0.902085 | 0.797695 | 0.140018 | +0.023120 |
| GR6J | 0.804772 | 0.899993 | 0.900841 | 0.825999 | 0.132532 | +0.115988 |

GR6J has the higher whole-holdout log-NSE in this run; GR4J has the smaller low-flow-subset
absolute error and bias. Both findings are retained. The comparison does not establish a general
ranking: it is one basin and one seed with a small optimization budget, model-specific default
search ranges, population sizes and initial stores. No seed, year or configuration was selected
using the holdout scores. The isolated harness was run once on 2026-12-09 with full calibration under the same protocol.
All fitted parameters and scores exactly match the 2026-12-05 run. No saved parameters were
supplied to this new run; the implementation hashes in `durance.json` identify its actual code.

Environment: Python 3.10.11, NumPy 1.26.4, pandas 2.3.3, SciPy 1.15.3. The result records
implementation file hashes; CSV export formatting or checkout line endings can change byte hashes
without changing the computation. Refer to the harness guide for the official R export and full command.
