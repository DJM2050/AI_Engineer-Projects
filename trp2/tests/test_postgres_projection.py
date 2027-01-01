import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.postgres_projection import PostgresCaseProjector



def test_projector_requires_connection_string():
    with pytest.raises(ValueError, match="postgres_connection_string_required"):
        PostgresCaseProjector("")


def test_projection_requires_project_scope_before_database_access():
    projector = PostgresCaseProjector("postgresql://not-used")
    principal = AuthenticatedPrincipal("user-1", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset({"cases:read"}))
    with pytest.raises(PermissionError, match="required_scope_missing"):
        projector.project_case(principal, case_id="CASE-1")


def test_projection_rejects_blank_case_identifier_before_database_access():
    projector = PostgresCaseProjector("postgresql://not-used")
    principal = AuthenticatedPrincipal("user-1", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset({"cases:project"}))
    with pytest.raises(ValueError, match="case_id_required"):
        projector.project_case(principal, case_id=" ")


def test_projection_read_requires_read_scope_before_database_access():
    projector = PostgresCaseProjector("postgresql://not-used")
    principal = AuthenticatedPrincipal("user-1", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset({"cases:project"}))
    with pytest.raises(PermissionError, match="required_scope_missing"):
        projector.get_projection(principal, case_id="CASE-1")
