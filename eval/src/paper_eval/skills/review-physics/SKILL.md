---
name: review-physics
description: Check physics manuscript claims against observables, units, instrument records and uncertainty. Use for an editorial review of measurements, simulations or theory.
---
Identify which measurement or derivation would have to change for the central conclusion to fail. Request an instrument specialist for unresolved signal questions and a theorist for ambiguous conventions.

1. **Claim and observable** Map the stated effect to a figure, quantity, axis, units, interval and run. Distinguish a schematic, reference and fit from a measurement.
2. **Physical scale** Substitute reported values after unit conversion. Check signs, dimensions, limiting assumptions and range. An effective parameter or different convention can change the comparison.
3. **Trace reuse** Relate flagged coordinates or repeated deviations to the conditions in the captions. Shared pickup and deliberately offset references can agree. Seek native run IDs and plotting history.
4. **Instrument history** Reconcile sampling rate, duration and acquisition times. Consider buffering, clocks, clipping and calibration dates before seeking a facility log.
5. **Samples and exclusions** Compare device counts, exclusions and yields to the batch or run inventory. Repeated sweeps on one device share variation.
6. **Uncertainty** Identify SD, SE, coverage factor, shared calibration and covariance. Independent averaging reduces random error. Common offsets may cancel in differences.
7. **Processing and fit** Trace filters, removed regions, fixed parameters and residuals. Identify which missing processing step or sensitivity analysis could change the estimate.
8. **Simulation** Map each output to inputs, boundary conditions, solver, seed and convergence check. Cached outputs and common seeds can repeat patterns.
9. **Theory** Follow assumptions into the central equation and a simple independent limit. Separate a derivation error from an attribution question.
