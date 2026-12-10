"""Content Builder agent (Deep Agents SDK, self-hosted).

Researches a topic via a `researcher` subagent, writes blog / LinkedIn / X
content following the brand manual (AGENTS.md) and skill playbooks (skills/),
and generates images with Gemini.

Run from this folder:
    uv run python content_writer.py "Write a blog post about deep agents"
    uv run langgraph dev          # LangSmith Studio (graph: content_builder)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Our own folder first, so `cb_tools` never collides with sales_assistant/tools.
sys.path.insert(0, str(HERE))

import yaml
from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import FilesystemBackend
from deepagents.backends.filesystem import _raise_if_symlink_loop

from cb_tools import generate_cover, generate_social_image, web_search
from models import model, strong_model

SYSTEM_PROMPT = (
    "You are a content writer. Follow the brand manual loaded from your memory "
    "and the matching playbook in /skills/ for each request (blog-post or "
    "social-media). Always research first by delegating to the `researcher` "
    "subagent, then write and save files to the paths the manual specifies."
)

TOOL_REGISTRY = {"web_search": web_search}
MODEL_REGISTRY = {"default": model, "strong": strong_model}


def load_subagents(path: Path = HERE / "subagents.yaml") -> list[dict]:
    """Turn subagents.yaml into deep-agent subagent specs."""
    specs = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    subagents = []
    for name, cfg in specs.items():
        unknown = [t for t in cfg.get("tools", []) if t not in TOOL_REGISTRY]
        if unknown:
            raise ValueError(f"subagent {name!r}: unknown tools {unknown}")
        spec = {
            "name": name,
            "description": cfg["description"].strip(),
            "system_prompt": cfg["system_prompt"],
            "tools": [TOOL_REGISTRY[t] for t in cfg.get("tools", [])],
            "model": MODEL_REGISTRY[cfg.get("model", "default")],
        }
        if name == "researcher":
            # The researcher may only write research notes.
            spec["permissions"] = [
                FilesystemPermission(operations=["read", "write"], paths=["/research/**"], mode="allow"),
                FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
            ]
        subagents.append(spec)
    return subagents


# Built at import time, NOT inside make_graph(): langgraph dev runs make_graph()
# on the event loop, and FilesystemBackend's Path.resolve() calls os.getcwd,
# which its blocking-call detector rejects. (Same pattern as sales_assistant.)
# virtual_mode=True confines every file op to this folder ("/" == HERE).
class WinSafeFilesystemBackend(FilesystemBackend):
    """FilesystemBackend that tolerates Windows extended-length paths.

    On Windows + Python 3.13, Path.resolve() of a path whose folders don't exist
    yet (e.g. /blogs/<new-slug>/post.md) can come back as '\\\\?\\D:\\...'. The
    stock root check then compares it with 'D:\\...' and wrongly raises
    "outside root directory". We strip that prefix before the same check.
    """

    _PREFIX = "\\\\?\\"

    def _resolve_path(self, key: str) -> Path:
        if os.name != "nt" or not self.virtual_mode:
            return super()._resolve_path(key)
        vpath = key if key.startswith("/") else "/" + key
        if ".." in vpath or vpath.startswith("~"):
            raise ValueError("Path traversal not allowed")
        full = (self.cwd / vpath.lstrip("/")).resolve()
        text = str(full)
        if text.startswith(self._PREFIX) and not text.upper().startswith(self._PREFIX + "UNC\\"):
            full = Path(text[len(self._PREFIX):])
        try:
            full.relative_to(self.cwd)
        except ValueError:
            raise ValueError(f"Path:{full} outside root directory: {self.cwd}") from None
        _raise_if_symlink_loop(full)
        return full


_backend = WinSafeFilesystemBackend(root_dir=str(HERE), virtual_mode=True)
_subagents = load_subagents()  # reads YAML from disk -> also do it at import


def create_content_writer():
    return create_deep_agent(
        model=strong_model,
        tools=[generate_cover, generate_social_image],
        system_prompt=SYSTEM_PROMPT,
        subagents=_subagents,
        skills=["/skills"],
        memory=["/AGENTS.md"],
        backend=_backend,
        name="content-builder",
    ).with_config({"recursion_limit": 60})


_graph = create_content_writer()


def make_graph():
    """Entry point for `langgraph dev` (see langgraph.json). No I/O here."""
    return _graph


def main() -> None:
    from rich.console import Console
    from rich.markdown import Markdown

    console = Console()
    prompt = " ".join(sys.argv[1:]) or "Write a blog post about building deep agents with LangChain"
    console.rule(f"[bold]Task:[/bold] {prompt}")
    agent = _graph

    final = None
    for chunk in agent.stream({"messages": [{"role": "user", "content": prompt}]}, stream_mode="updates"):
        for node, update in chunk.items():
            for msg in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                for call in getattr(msg, "tool_calls", None) or []:
                    args = call.get("args", {})
                    hint = args.get("subagent_type") or args.get("file_path") or args.get("slug") or ""
                    console.print(f"[cyan]→ {call['name']}[/cyan] {hint}")
                if getattr(msg, "type", "") == "ai" and msg.content and not getattr(msg, "tool_calls", None):
                    final = msg.content
    console.rule("[bold green]Done")
    if final:
        console.print(Markdown(final if isinstance(final, str) else str(final)))
    console.print(f"\nOutputs are under: {HERE}")


if __name__ == "__main__":
    main()
