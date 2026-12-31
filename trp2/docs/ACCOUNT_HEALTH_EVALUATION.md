# Account Health Baseline — Evaluation Protocol

## Purpose

Evaluate a transparent rule-based B2B account-health heuristic. This is a prioritization aid, not a machine-learning churn model, probability estimate or substitute for a Customer Success Manager.

## Fixture

The synthetic fixture is in `data/synthetic_account_signals.csv`. It contains six deliberately small examples to exercise healthy, watch, at-risk and insufficient-data outcomes. It is a smoke-test fixture, not a statistically representative benchmark.

## Procedure

1. Load each row using the versioned account-signal contract.
2. Run `assess_account_health` with the normalized values.
3. Compare the returned status with `expected_status`.
4. Inspect reason codes and data-quality flags.
5. Record disagreements and revise rules only with a documented rationale.
6. Freeze a separate holdout set before reporting any generalization claim.

## Metrics

- Status accuracy and macro-F1 on a sufficiently sized labeled set.
- False-negative rate for at-risk accounts.
- False-positive rate for healthy accounts.
- Coverage: proportion of accounts receiving a score rather than insufficient-data.
- Reason-code agreement with reviewer annotations.
- Calibration is not applicable to the current heuristic score; do not describe the score as a probability.

## Limitations

The six-row fixture only verifies deterministic behavior and edge cases. It cannot establish business impact, predictive validity or fairness across customer segments. Real deployment requires representative, permissioned historical data, documented label definitions, temporal validation and customer-success review.
