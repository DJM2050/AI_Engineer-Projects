import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy


def principal(scopes):
    return AuthenticatedPrincipal(
        "operator-1", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset(scopes)
    )


def test_read_tool_is_allowed_with_scope_and_budget():
    policy = ToolPolicy((ToolDefinition("account_lookup", "accounts:read", "read"),))
    result = policy.evaluate(principal({"accounts:read"}), "account_lookup",
                             ExecutionBudget(5, 1000), 100)
    assert result.allowed is True
    assert result.requires_human_approval is False


def test_write_tool_requires_human_approval():
    policy = ToolPolicy((ToolDefinition("crm_update", "crm:write", "write"),))
    result = policy.evaluate(principal({"crm:write"}), "crm_update",
                             ExecutionBudget(5, 1000), 100)
    assert result.allowed is True
    assert result.requires_human_approval is True


def test_unknown_tool_is_denied_by_default():
    policy = ToolPolicy(())
    result = policy.evaluate(principal({"accounts:read"}), "shell_exec",
                             ExecutionBudget(5, 1000), 100)
    assert result.allowed is False
    assert result.reason == "tool_not_allowlisted"


def test_missing_scope_is_denied():
    policy = ToolPolicy((ToolDefinition("account_lookup", "accounts:read", "read"),))
    result = policy.evaluate(principal({"tickets:read"}), "account_lookup",
                             ExecutionBudget(5, 1000), 100)
    assert result.reason == "required_scope_missing"


def test_call_budget_exhaustion_is_denied():
    policy = ToolPolicy((ToolDefinition("account_lookup", "accounts:read", "read"),))
    result = policy.evaluate(principal({"accounts:read"}), "account_lookup",
                             ExecutionBudget(2, 1000, calls_used=2), 10)
    assert result.reason == "tool_call_budget_exhausted"


def test_token_budget_exhaustion_is_denied():
    policy = ToolPolicy((ToolDefinition("account_lookup", "accounts:read", "read"),))
    result = policy.evaluate(principal({"accounts:read"}), "account_lookup",
                             ExecutionBudget(2, 100, estimated_tokens_used=90), 20)
    assert result.reason == "token_budget_exhausted"


def test_budget_rejects_negative_limits():
    with pytest.raises(ValueError, match="budget_values_must_be_non_negative"):
        ExecutionBudget(-1, 100)


def test_tool_definition_rejects_empty_scope():
    with pytest.raises(ValueError, match="tool_name_and_scope_required"):
        ToolDefinition("account_lookup", " ", "read")


def test_tool_policy_rejects_duplicate_tool_names():
    definition = ToolDefinition("account_lookup", "accounts:read", "read")
    with pytest.raises(ValueError, match="duplicate_tool_definition"):
        ToolPolicy((definition, definition))
