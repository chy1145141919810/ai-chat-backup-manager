from __future__ import annotations

import json
from pathlib import Path, PureWindowsPath

import pytest

from app.security import is_sensitive_path, redact_text

SAMPLES = json.loads(
    (Path(__file__).parent / "fixtures" / "secrets.json").read_text(encoding="utf-8")
)
SECRETS = ["".join(sample["parts"]) for sample in SAMPLES["secrets"]]
SECRET_NAMES = [sample["name"] for sample in SAMPLES["secrets"]]


@pytest.mark.parametrize(
    "path",
    [
        "auth.json",
        "/data/AUTH.JSON",
        "C:\\data\\.credentials.json",
        "/data/.sandbox-secrets",
        "/data/.sandbox-secrets/nested/token.txt",
        ".env",
        ".env.local",
        "id_rsa",
        "id_ed25519",
        "server.pem",
        "server.key",
    ],
)
def test_sensitive_files_are_blocked(path: str) -> None:
    assert is_sensitive_path(path)


@pytest.mark.parametrize(
    "path", ["session.jsonl", "conversations.json", "author.json", "environment.md", "keys/a.md"]
)
def test_ordinary_files_are_allowed(path: str) -> None:
    assert not is_sensitive_path(path)


@pytest.mark.parametrize("secret", SECRETS, ids=SECRET_NAMES)
def test_secrets_are_masked(secret: str) -> None:
    result = redact_text(f"before {secret} after")
    assert secret not in result
    assert result.startswith("before [REDACTED_")
    assert result.endswith("] after")


def test_bearer_tokens_and_assignments_are_masked() -> None:
    result = redact_text(
        "Authorization: Bearer fake.token-value_123456\n"
        'API_KEY="fake-value-abcdef"\n'
        '{"client_secret": "fake-value-ghijkl"}\n'
        "password: fake-value-mnopqr"
    )
    assert "Authorization: Bearer [REDACTED_TOKEN]" in result
    assert "fake" not in result


@pytest.mark.parametrize("complete", [True, False])
def test_private_key_blocks_are_masked(complete: bool) -> None:
    label = "PRIVATE KEY-----"
    block = f"-----BEGIN RSA {label}\nRkFLRQ==\nRkFLRQ==\n"
    if complete:
        block += f"-----END RSA {label}"
    result = redact_text(f"key:\n{block}")
    assert "RkFLRQ" not in result
    assert "[REDACTED_PRIVATE_KEY]" in result


@pytest.mark.parametrize("path", SAMPLES["paths"])
@pytest.mark.parametrize("template", ["{}", "Open {} now", "打开{}，然后继续", '"{}"', "`{}`"])
def test_absolute_paths_are_masked(path: str, template: str) -> None:
    assert redact_text(template.format(path)) == template.format("[REDACTED_PATH]")


def test_home_directory_with_spaces_is_masked_without_a_trailing_separator() -> None:
    home = PureWindowsPath("C:\\Users\\Alice Example")
    assert redact_text("cd C:\\Users\\Alice Example", home=home) == "cd [REDACTED_PATH]"


@pytest.mark.parametrize("text", SAMPLES["harmless"])
def test_harmless_text_is_untouched(text: str) -> None:
    assert redact_text(text) == text


def test_redaction_is_idempotent() -> None:
    once = redact_text("\n".join([*SECRETS, *SAMPLES["paths"], "token = fake-value-abcdef"]))
    assert redact_text(once) == once
