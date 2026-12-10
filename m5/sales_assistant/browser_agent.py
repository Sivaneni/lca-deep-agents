# python/m5/sales_assistant/browser_agent.py
"""The web-navigator subagent: reads data from websites in a logged-in browser.

It drives a real (headed) Chromium through the Playwright MCP server, with a
read-only subset of its tools plus `human_checkpoint`, a no-op tool whose only
job is to trigger an interrupt so Jane can log in / pass MFA in the open window.

Why one long-lived browser session: by default MultiServerMCPClient opens a new
MCP session (a new browser) per tool call, so `browser_navigate` and
`browser_snapshot` would land in different browsers. And langgraph dev calls
make_graph() for every run, while an interrupt *ends* the run — a per-run
session would close the browser the moment human_checkpoint pauses, before Jane
could log in. So one background task owns the session for the life of the
server process and every run reuses it. The --user-data-dir profile can only be
opened by one browser at a time, which this also respects.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from langchain.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from tools.redact import RedactSensitiveMiddleware

from models import model

try:  # langgraph dev's blocking-call detector; absent outside dev
    from blockbuster.blockbuster import blockbuster_skip
except ImportError:
    blockbuster_skip = None

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent

PROFILE = str(HERE / "browser_profile")  # keeps cookies between runs — never commit it

PLAYWRIGHT_SERVER = {
    "playwright": {
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@playwright/mcp@0.0.83",  # pinned: tool args change between releases
                 "--user-data-dir", PROFILE,
                 "--output-dir", str(HERE / "outputs" / "browser")],
        # NOT --headless: Jane must see the window to log in
    }
}

# Read-only subset of the Playwright tools: no typing, forms, uploads or JS
READ_TOOLS = {
    "browser_navigate", "browser_navigate_back", "browser_snapshot",
    "browser_wait_for", "browser_click", "browser_press_key",
    "browser_tabs", "browser_take_screenshot",
}


@tool
def human_checkpoint(reason: str) -> str:
    """Pause so the human can act in the open browser (login, MFA, captcha,
    cookie banner). Call this instead of trying to log in yourself."""
    return "Human finished. Take a fresh browser_snapshot before continuing."


NAVIGATOR_PROMPT = """You read data from websites in a logged-in browser.
- Go to pages by URL with browser_navigate; click only when there is no URL.
- After each navigation: browser_wait_for the expected text, then browser_snapshot.
- If you see a sign-in, MFA or captcha page, call human_checkpoint. Never type credentials.
- Never click buttons that change things: Delete, Terminate, Stop, Create,
  Launch, Modify, Save, Submit, Confirm.
- Write the full extracted data to the file path you were given as a Markdown table.
- Return only a 3–5 line summary plus the file path. Never paste raw snapshots."""


def make_web_navigator(pw_tools: list) -> dict:
    return {
        "name": "web-navigator",
        "description": ("Opens websites in a logged-in browser and extracts data. "
                        "Give it the exact URLs, the fields to return, and an output file path."),
        "system_prompt": NAVIGATOR_PROMPT,
        "tools": [t for t in pw_tools if t.name in READ_TOOLS] + [human_checkpoint],
        "model": model,
        "middleware": [RedactSensitiveMiddleware()],
        "interrupt_on": {
            "human_checkpoint": True,
            # Jane approves every click until the browser login is a read-only identity.
            "browser_click": {"allowed_decisions": ["approve", "reject"]},
        },
    }


# The process-wide session: the task that holds it open, and a future for its tools.
_session: dict = {}


async def _hold_session(ready: asyncio.Future) -> None:
    # On Windows, mcp's stdio_client resolves "npx" with shutil.which (a blocking
    # os.access) and spawns it via subprocess.Popen; langgraph dev's blockbuster
    # rejects both on the event loop. Allow blocking for this task only.
    if blockbuster_skip is not None:
        blockbuster_skip.set(True)
    try:
        async with MultiServerMCPClient(PLAYWRIGHT_SERVER).session("playwright") as session:
            ready.set_result(await load_mcp_tools(session))
            await asyncio.Event().wait()  # keep the browser open until the server stops
    except Exception as exc:
        if not ready.done():
            ready.set_exception(exc)
        else:
            logger.warning("Playwright MCP session ended; it restarts on the next run.", exc_info=True)


async def get_playwright_tools() -> list:
    """Playwright MCP tools bound to the shared browser session ([] if it can't start).

    Starts the session on first call, and again if it has died since.
    """
    task = _session.get("task")
    if task is None or task.done():
        ready = asyncio.get_running_loop().create_future()
        _session["ready"] = ready
        _session["task"] = asyncio.create_task(_hold_session(ready))
    try:
        return await asyncio.shield(_session["ready"])
    except Exception:
        logger.warning("Playwright MCP unavailable — web-navigator subagent disabled.", exc_info=True)
        return []
