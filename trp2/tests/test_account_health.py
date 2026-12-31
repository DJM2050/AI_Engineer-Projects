import pytest

from clientops.account_health import AccountSignals, assess_account_health


def test_healthy_account_has_high_score():
    result = assess_account_health(AccountSignals(
        active_users=90, licensed_users=100,
        open_high_priority_tickets=0, oldest_high_priority_ticket_days=0,
        onboarding_incomplete=False, invoice_overdue_days=0,
        days_to_renewal=120,
    ))
    assert result.status == "healthy"
    assert result.score == 100
    assert result.reasons == ()


def test_at_risk_account_explains_multiple_signals():
    result = assess_account_health(AccountSignals(
        active_users=10, licensed_users=100,
        open_high_priority_tickets=4, oldest_high_priority_ticket_days=9,
        onboarding_incomplete=True, invoice_overdue_days=45,
        days_to_renewal=20,
    ))
    assert result.status == "at_risk"
    assert result.score == 0
    assert "low_product_adoption_below_25_percent" in result.reasons
    assert "onboarding_incomplete" in result.reasons
    assert "renewal_within_30_days_requires_csm_review" in result.reasons


def test_inconsistent_usage_data_is_not_scored():
    result = assess_account_health(AccountSignals(
        active_users=12, licensed_users=10,
        open_high_priority_tickets=0, oldest_high_priority_ticket_days=0,
        onboarding_incomplete=False, invoice_overdue_days=0,
    ))
    assert result.status == "insufficient_data"
    assert result.score is None
    assert result.data_quality_flags == ("active_users_exceed_licensed_users",)


def test_invalid_negative_signal_is_rejected():
    with pytest.raises(ValueError, match="signal_values_must_be_non_negative"):
        assess_account_health(AccountSignals(
            active_users=-1, licensed_users=10,
            open_high_priority_tickets=0, oldest_high_priority_ticket_days=0,
            onboarding_incomplete=False, invoice_overdue_days=0,
        ))
