"""Explainable B2B account-health baseline; not a predictive churn model."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class AccountSignals:
    """Normalized, synthetic-friendly signals for one account and one observation window."""

    active_users: int
    licensed_users: int
    open_high_priority_tickets: int
    oldest_high_priority_ticket_days: int
    onboarding_incomplete: bool
    invoice_overdue_days: int
    days_to_renewal: int | None = None


@dataclass(frozen=True)
class AccountHealth:
    status: Literal["healthy", "watch", "at_risk", "insufficient_data"]
    score: int | None
    reasons: tuple[str, ...]
    data_quality_flags: tuple[str, ...]


def assess_account_health(signals: AccountSignals) -> AccountHealth:
    """Return a transparent rule-based score with explicit data-quality checks.

    The score is a demo heuristic (0-100), not a calibrated probability of churn.
    """
    numeric = (
        signals.active_users,
        signals.licensed_users,
        signals.open_high_priority_tickets,
        signals.oldest_high_priority_ticket_days,
        signals.invoice_overdue_days,
    )
    if any(value < 0 for value in numeric):
        raise ValueError("signal_values_must_be_non_negative")
    if signals.days_to_renewal is not None and signals.days_to_renewal < 0:
        raise ValueError("days_to_renewal_must_be_non_negative")
    if signals.active_users > signals.licensed_users:
        return AccountHealth(
            "insufficient_data", None, (),
            ("active_users_exceed_licensed_users",),
        )
    if signals.licensed_users == 0:
        return AccountHealth("insufficient_data", None, (), ("licensed_users_is_zero",))

    score = 100
    reasons: list[str] = []
    adoption = signals.active_users / signals.licensed_users
    if adoption < 0.25:
        score -= 30
        reasons.append("low_product_adoption_below_25_percent")
    elif adoption < 0.50:
        score -= 15
        reasons.append("product_adoption_below_50_percent")

    if signals.open_high_priority_tickets >= 3:
        score -= 25
        reasons.append("three_or_more_open_high_priority_tickets")
    elif signals.open_high_priority_tickets > 0:
        score -= 10
        reasons.append("open_high_priority_ticket")

    if signals.oldest_high_priority_ticket_days >= 7:
        score -= 15
        reasons.append("high_priority_ticket_older_than_seven_days")

    if signals.onboarding_incomplete:
        score -= 15
        reasons.append("onboarding_incomplete")

    if signals.invoice_overdue_days >= 30:
        score -= 20
        reasons.append("invoice_overdue_at_least_30_days")
    elif signals.invoice_overdue_days > 0:
        score -= 10
        reasons.append("invoice_overdue")

    if signals.days_to_renewal is not None and signals.days_to_renewal <= 30:
        reasons.append("renewal_within_30_days_requires_csm_review")

    score = max(0, score)
    status: Literal["healthy", "watch", "at_risk"] = (
        "at_risk" if score < 50 else "watch" if score < 80 else "healthy"
    )
    return AccountHealth(status, score, tuple(reasons), ())
