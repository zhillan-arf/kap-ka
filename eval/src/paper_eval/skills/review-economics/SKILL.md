---
name: review-economics
description: Trace economics estimates to data editions, panels, estimation assumptions and replication records for an editorial check.
---
Follow the headline estimate through the chain from the original vintage to the published table. Agreement after processing cannot authenticate the source. Refer identification questions to an econometrician.

1. **Data provenance** List vintage, availability date, geography, currency, price year and series units. Check revisions and backcasts before inferring a chronology problem.
2. **Sample construction** Reconcile observations after restrictions, joins and entity-time keys. Only impose a units times years bound when one row per unit-year is explicitly claimed.
3. **Transformations** Trace deflation, seasonality, logs, zero handling, imputation and outlier rules. Identify a sensitivity comparison for constructed values.
4. **Table reuse** Compare flagged rows, coefficients, SEs, sample sizes and notes across specifications. Shared samples, rescaling and stale filenames compete. The earliest occurrence can also be wrong.
5. **Replication** Map README, software, seeds, restricted inputs, scripts and generated outputs. Request an authorized isolated rerun with a fresh output directory.
6. **Inference** Check clustering, weights, absorbed effects and small-sample corrections against the reported uncertainty.
7. **Causal claims** Align policy timing, eligibility and comparison groups. Check anticipation, spillovers and staggered event-time coding.
8. **Experiments** Align registration, randomization unit, aggregate recruitment and attrition. Separate noncompliance from changed assignment.
9. **Structural or theoretical work** Trace calibration targets, assumptions, convergence and sensitivity. Multiple equilibria can be legitimate.
