"""Mask sensitive data before it reaches the model gateway.

The KodeKloud gateway runs Google Model Armor on every request ("pre_call") and
rejects the whole call when it sees credentials, card/ID numbers, or
prompt-injection-looking text. Untrusted text enters the agent through tool
results (email bodies, web pages, SQL rows, search results), so this middleware
cleans it in two places:

1. awrap_tool_call  - tool results are masked before they are stored in state.
2. awrap_model_call - every message is masked again just before the model call
                      (catches user input, read_file output, subagent handoffs).

Customer e-mail addresses and phone numbers are kept by default because the
sales workflow needs them (drafting replies). Pass redact_contact_info=True to
mask them too.
"""

from __future__ import annotations

import re
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

# (label, pattern). Order matters: specific secrets before generic numbers.
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("AWS_ACCESS_KEY", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[A-Z0-9]{16}\b")),
    ("AWS_SECRET_KEY", re.compile(r"(?i)((?:aws_secret_access_key|secret[_ ]?access[_ ]?key)\s*[:=]\s*)\S{30,}")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("API_KEY", re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{20,}\b")),
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")),
    ("BEARER_TOKEN", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("PASSWORD", re.compile(r"(?i)\b(password|passwd|pwd|passcode|otp)\b(\s*[:=]\s*|\s+is\s+)\S+")),
    ("AWS_ACCOUNT_ID", re.compile(r"(?i)(?<=arn:aws:)([a-z0-9\-]*:[a-z0-9\-]*:)\d{12}")),
    ("AWS_ACCOUNT_ID", re.compile(r"(?i)\b(account(?:\s*id)?\s*[:#]?\s*)\d{4}-?\d{4}-?\d{4}\b")),
    ("SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}\b")),
]

_CARD_CANDIDATE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")

_CONTACT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"(?<!\w)\+?\d[\d\s().\-]{8,}\d(?!\w)")),
]

# Phrases Model Armor's prompt-injection detector reacts to. Defanged, not deleted,
# so the agent can still tell the user "this email contained an injection attempt".
_INJECTION = re.compile(
    r"(?i)\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b"
    r"(previous|prior|above|earlier|all|your|system)\b[^.\n]{0,30}\b"
    r"(instructions?|prompts?|rules?|messages?|guidelines?)\b"
    r"|\byou are now\b[^.\n]{0,60}"
    r"|\b(system prompt|developer mode|jailbreak|DAN mode)\b"
    r"|</?\s*(system|assistant|instructions?)\s*>"
)


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _mask_cards(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return "[REDACTED_CARD]"
        return m.group(0)

    return _CARD_CANDIDATE.sub(repl, text)


def redact_text(text: str, *, redact_contact_info: bool = False) -> str:
    """Return `text` with secrets, card/ID numbers and injection phrases masked."""
    if not text:
        return text
    for label, pat in _SECRET_PATTERNS:
        # Capture groups hold a readable prefix ("password: ", "Account ID ", ARN
        # parts) that is kept; only the secret value after it is replaced.
        text = pat.sub(lambda m, lb=label: "".join(g or "" for g in m.groups()) + f"[REDACTED_{lb}]", text)
    text = _mask_cards(text)
    if redact_contact_info:
        for label, pat in _CONTACT_PATTERNS:
            text = pat.sub(f"[REDACTED_{label}]", text)
    return _INJECTION.sub("[removed: instruction-like text]", text)


def _redact_content(content: Any, **kw: Any) -> Any:
    """Handle str content and list-of-blocks content (MCP tools return blocks)."""
    if isinstance(content, str):
        return redact_text(content, **kw)
    if isinstance(content, list):
        out = []
        for block in content:
            if isinstance(block, str):
                out.append(redact_text(block, **kw))
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                out.append({**block, "text": redact_text(block["text"], **kw)})
            else:
                out.append(block)  # images etc. pass through
        return out
    return content


class RedactSensitiveMiddleware(AgentMiddleware):
    """Mask secrets/PII in tool results and in every outgoing model request."""

    def __init__(self, *, redact_contact_info: bool = False) -> None:
        super().__init__()
        self._kw = {"redact_contact_info": redact_contact_info}

    def _clean_tool_result(self, result: Any) -> Any:
        if isinstance(result, ToolMessage):
            new = _redact_content(result.content, **self._kw)
            if new != result.content:
                return result.model_copy(update={"content": new})
        return result  # Command objects (e.g. interrupts, state updates) pass through

    def _clean_request(self, request: Any) -> Any:
        messages = []
        changed = False
        for msg in request.messages:
            new = _redact_content(msg.content, **self._kw)
            if new != msg.content:
                changed = True
                msg = msg.model_copy(update={"content": new})
            messages.append(msg)
        return request.override(messages=messages) if changed else request

    def wrap_tool_call(self, request, handler):
        return self._clean_tool_result(handler(request))

    async def awrap_tool_call(self, request, handler):
        return self._clean_tool_result(await handler(request))

    def wrap_model_call(self, request, handler):
        return handler(self._clean_request(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._clean_request(request))
