# python/m5/sales_assistant/mcp/gmail_mcp_server.py
"""A real Gmail MCP server — drop-in replacement for mock_mail_server.py.

Exposes the SAME three tools over HTTP (streamable-http transport) on port 5002,
so the agent, the inbox-manager prompt, and the `interrupt_on` gate on
`mail_create_draft` keep working unchanged:

    mail_list_messages(query)            -> summaries of inbox mail
    mail_read_message(message_id)        -> the full body of one message
    mail_create_draft(to, subject, body) -> save a draft in Gmail (never sends)

Auth lives here, in the server — not in the agent. The server runs Google's
OAuth "Desktop app" flow once, caches the token, and calls the Gmail API with
it. There is deliberately no send tool.

One-time setup:
    1. Google Cloud Console: enable the Gmail API, create an OAuth client of
       type "Desktop app", download its JSON to
       mcp/credentials/client_secret.json
    2. Authorize (opens a browser, writes mcp/credentials/gmail_token.json):
       uv run --with google-api-python-client --with google-auth-oauthlib \\
           python mcp/gmail_mcp_server.py --auth

Then ./start.sh picks this server automatically when the token exists.
"""

from __future__ import annotations

import base64
import os
import re
import sys
from email.message import EmailMessage
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from mcp.server.fastmcp import FastMCP

# readonly: list/read mail. compose: create drafts. Note that Google has no
# drafts-only scope — compose would also allow sending — so the guarantee that
# nothing is sent comes from this server never exposing a send tool.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]

_CRED_DIR = Path(__file__).resolve().parent / "credentials"  # gitignored
CLIENT_SECRET_FILE = Path(os.environ.get("GMAIL_CLIENT_SECRET_FILE", _CRED_DIR / "client_secret.json"))
TOKEN_FILE = Path(os.environ.get("GMAIL_TOKEN_FILE", _CRED_DIR / "gmail_token.json"))

MAX_LIST = 20

mcp = FastMCP("gmail", host="127.0.0.1", port=5002)


def _load_credentials(*, allow_browser: bool) -> Credentials:
    """Return valid credentials, refreshing or (if allowed) running the OAuth flow."""
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            # Refresh token expired/revoked (e.g. 7-day limit on "Testing" OAuth apps).
            if not allow_browser:
                raise SystemExit(
                    f"Gmail token at {TOKEN_FILE} can no longer be refreshed ({e}). "
                    "Run once with --auth to re-authorize."
                )
            creds = None
    if creds and creds.valid:
        pass
    elif allow_browser:
        if not CLIENT_SECRET_FILE.exists():
            raise SystemExit(f"OAuth client file not found: {CLIENT_SECRET_FILE}")
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
        creds = flow.run_local_server(port=0)
    else:
        raise SystemExit(
            f"No valid Gmail token at {TOKEN_FILE}. Run once with --auth to authorize."
        )
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


def _gmail():
    # A fresh client per call: the underlying httplib2 transport isn't thread-safe.
    return build("gmail", "v1", credentials=_load_credentials(allow_browser=False), cache_discovery=False)


def _header(headers: list[dict], name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")


def _extract_body(payload: dict) -> str:
    """Prefer the text/plain part; fall back to text/html with tags stripped."""
    plain, html = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            html.append(_decode(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    if plain:
        return "\n".join(plain).strip()
    if html:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", "\n".join(html), flags=re.S | re.I)
        text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
        return re.sub(r"<[^>]+>", "", text).strip()
    return ""


@mcp.tool()
def mail_list_messages(query: str = "") -> list[dict]:
    """List messages in the inbox (newest first, up to 20).

    Returns a summary (id, sender, subject, date, snippet) for each message —
    not the full body. Use read_message to open one. The optional ``query`` is
    Gmail search syntax (e.g. ``quote``, ``from:alice@example.com``,
    ``subject:"quote request" newer_than:7d``); leave it empty to list the inbox.
    """
    try:
        svc = _gmail()
        resp = (
            svc.users()
            .messages()
            .list(userId="me", labelIds=["INBOX"], q=query.strip() or None, maxResults=MAX_LIST)
            .execute()
        )
        out = []
        for ref in resp.get("messages", []):
            m = (
                svc.users()
                .messages()
                .get(userId="me", id=ref["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"])
                .execute()
            )
            headers = m.get("payload", {}).get("headers", [])
            out.append(
                {
                    "id": m["id"],
                    "from": _header(headers, "From"),
                    "subject": _header(headers, "Subject"),
                    "date": _header(headers, "Date"),
                    "snippet": m.get("snippet", ""),
                }
            )
        return out
    except HttpError as e:
        return [{"error": f"Gmail API error: {e}"}]


@mcp.tool()
def mail_read_message(message_id: str) -> dict:
    """Return the full message (sender, subject, date, complete body) by id."""
    try:
        m = _gmail().users().messages().get(userId="me", id=message_id, format="full").execute()
    except HttpError as e:
        return {"error": f"No message with id {message_id!r} ({e})."}
    payload = m.get("payload", {})
    headers = payload.get("headers", [])
    return {
        "id": m["id"],
        "from": _header(headers, "From"),
        "to": _header(headers, "To"),
        "subject": _header(headers, "Subject"),
        "date": _header(headers, "Date"),
        "body": _extract_body(payload),
    }


@mcp.tool()
def mail_create_draft(to: str, subject: str, body: str) -> dict:
    """Save a reply to the Gmail drafts folder. Does NOT send.

    The draft is staged for the human to review and send from Gmail. A
    human-in-the-loop gate runs before this tool, so a draft is only written
    after explicit approval.
    """
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    try:
        draft = _gmail().users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    except HttpError as e:
        return {"error": f"Gmail API error: {e}"}
    return {"status": "draft_saved", "draft_id": draft["id"], "to": to, "subject": subject}


if __name__ == "__main__":
    if "--auth" in sys.argv:
        _load_credentials(allow_browser=True)
        print(f"Authorized. Token saved to {TOKEN_FILE}")
    else:
        _load_credentials(allow_browser=False)  # fail fast before serving
        mcp.run(transport="streamable-http")
