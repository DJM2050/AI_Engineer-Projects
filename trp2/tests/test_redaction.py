from clientops.redaction import PatternRedactor


def test_redacts_common_secrets_and_email_without_retaining_original_values():
    source = (
        "Contact alice@example.com; Bearer abcdefghijklmnopqrstuvwxyz123456; "
        "AWS AKIA1234567890ABCDEF; GitHub ghp_abcdefghijklmnopqrstuvwxyz123456; "
        "-----BEGIN PRIVATE KEY-----secret-material-----END PRIVATE KEY-----"
    )
    result = PatternRedactor().redact(source)
    assert "alice@example.com" not in result.text
    assert "abcdefghijklmnopqrstuvwxyz123456" not in result.text
    assert "AKIA1234567890ABCDEF" not in result.text
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in result.text
    assert "secret-material" not in result.text
    assert result.counts == {
        "private_key": 1,
        "bearer_token": 1,
        "aws_access_key": 1,
        "github_token": 1,
        "email": 1,
    }


def test_redaction_leaves_unmatched_text_unchanged():
    source = "Northstar onboarding status is ready."
    result = PatternRedactor().redact(source)
    assert result.text == source
    assert result.counts == {}
