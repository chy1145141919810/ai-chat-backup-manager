"""Credential blocklist and text redaction.

``is_sensitive_path`` decides which files must never be opened or recorded.
``redact_text`` masks secrets and local paths in text that is about to leave the vault.
Redaction is pattern based: it lowers the risk of a leak, it cannot rule one out.
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from pathlib import PurePath

from app.config import home_dir

_SENSITIVE_DIRECTORIES = frozenset({".sandbox-secrets", ".ssh", ".gnupg", ".aws"})
_SENSITIVE_FILENAMES = frozenset(
    {
        "auth.json",
        ".credentials.json",
        "credentials.json",
        ".sandbox-secrets",
        ".env",
        ".netrc",
        "_netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
    }
)
_SENSITIVE_PATTERNS = (
    ".env.*",
    "*.env",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    "*.pem",
    "*.key",
    "*.p8",
    "*.p12",
    "*.pfx",
    "*.ppk",
    "*.jks",
    "*.keystore",
)

MASK_PRIVATE_KEY = "[REDACTED_PRIVATE_KEY]"
MASK_API_KEY = "[REDACTED_API_KEY]"
MASK_TOKEN = "[REDACTED_TOKEN]"
MASK_SECRET = "[REDACTED_SECRET]"
MASK_PATH = "[REDACTED_PATH]"


def is_sensitive_path(path: str | PurePath) -> bool:
    """Return True when ``path`` names, or lies inside, a known credential store."""
    parts = [part.lower() for part in re.split(r"[\\/]+", str(path)) if part]
    if not parts:
        return False
    if any(part in _SENSITIVE_DIRECTORIES for part in parts):
        return True
    name = parts[-1]
    return name in _SENSITIVE_FILENAMES or any(
        fnmatchcase(name, pattern) for pattern in _SENSITIVE_PATTERNS
    )


# Order matters: whole blocks first, then specific tokens, then generic assignments.
_SECRET_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        # A block whose END line was cut off is masked to the end of the text.
        re.compile(
            r"-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----"
            r".*?(?:-----END (?:[A-Z0-9]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----|\Z)",
            re.DOTALL,
        ),
        MASK_PRIVATE_KEY,
    ),
    (
        re.compile(r"(?i)\b(bearer|basic)(\s+)(?=[^\s]*[0-9._=+/-])[A-Za-z0-9._~+/=-]{12,}"),
        rf"\1\2{MASK_TOKEN}",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"),
        MASK_TOKEN,
    ),
    (
        re.compile(
            r"\b(?:"
            r"sk-[A-Za-z0-9_-]{16,}"  # Anthropic and OpenAI
            r"|AIza[A-Za-z0-9_-]{30,}"  # Google
            r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
            r"|glpat-[A-Za-z0-9_-]{16,}"
            r"|hf_[A-Za-z0-9]{20,}"
            r"|npm_[A-Za-z0-9]{30,}"
            r"|xox[abeoprs]-[A-Za-z0-9-]{10,}"
            r"|(?:AKIA|ASIA)[A-Z0-9]{16}"
            r"|[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"
            r")"
        ),
        MASK_API_KEY,
    ),
    (
        re.compile(
            r"""(?ix)
            \b([\w-]{0,40}(?:api[_-]?key|secret|token(?!s|iz)|passwd|password)[\w-]{0,40}
            ["']?\s{0,4}[:=]\s{0,4}["']?)
            (?!\[REDACTED)[^\s"',;]{8,}
            """
        ),
        rf"\1{MASK_SECRET}",
    ),
)

_PATH_END = r"""\s\\/:*?"'<>|`,;)\]}，。；：、）】》」"""
_PATH_RULES: tuple[re.Pattern[str], ...] = (
    # C:\dir with spaces\file, including JSON-escaped double backslashes
    re.compile(
        r"(?<![A-Za-z0-9])[A-Za-z]:\\+(?:[^\\/:*?\"<>|\r\n]{1,255}\\+)*" rf"[^{_PATH_END}]*"
    ),
    # C:/dir/file
    re.compile(rf"(?<![A-Za-z0-9])[A-Za-z]:/+(?:[^{_PATH_END}]+/+)*[^{_PATH_END}]*"),
    # \\server\share\file
    re.compile(rf"(?<![A-Za-z0-9_\\])\\\\[\w.$-]+(?:\\+[^{_PATH_END}]+)+\\*"),
    # /home/user/file, /Users/user/file, /c/Users/user/file, file:///...
    re.compile(
        r"(?<![A-Za-z0-9_.~/\\-])(?:file://)?"
        r"/(?:[a-z]/Users|Users|home|root|mnt|media|Volumes|private|var|tmp|opt|srv|etc|usr)"
        rf"/(?:[^{_PATH_END}]+/+)*[^{_PATH_END}]*"
    ),
)


def _home_rule(home: PurePath) -> re.Pattern[str] | None:
    """Match this user's home directory literally, so names with spaces are covered."""
    parts = [part for part in re.split(r"[\\/]+", str(home)) if part]
    if len(parts) < 2:
        return None
    prefix = r"[\\/]+" if str(home)[0] in "\\/" else ""
    body = r"[\\/]+".join(re.escape(part) for part in parts)
    return re.compile(
        rf"{prefix}{body}(?![A-Za-z0-9_.-])(?:[\\/]+[^{_PATH_END}]+)*[\\/]*", re.IGNORECASE
    )


def redact_text(text: str, *, home: PurePath | None = None) -> str:
    """Mask private keys, API keys, tokens, secret assignments and absolute local paths."""
    for pattern, replacement in _SECRET_RULES:
        text = pattern.sub(replacement, text)
    if rule := _home_rule(home or home_dir()):
        text = rule.sub(MASK_PATH, text)
    for pattern in _PATH_RULES:
        text = pattern.sub(MASK_PATH, text)
    return text
