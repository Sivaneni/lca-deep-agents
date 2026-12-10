# Content Builder agent

A Deep Agents content writer: research → write → image, driven by
`AGENTS.md` (brand manual) and `skills/` (playbooks).

```
content_builder/
├── AGENTS.md            # brand voice, pillars, file locations (memory)
├── skills/
│   ├── blog-post/SKILL.md
│   └── social-media/SKILL.md
├── subagents.yaml       # researcher subagent (Tavily web_search)
├── cb_tools.py          # web_search, generate_cover, generate_social_image
├── content_writer.py    # agent factory + CLI
└── langgraph.json       # for `langgraph dev`
```

## Keys (in `lca-deepagents/python/.env`)
- `OPENROUTER_API_KEY` – already used by `models.py`
- `TAVILY_API_KEY` – research (already set)
- `GOOGLE_API_KEY` – **add this for images**. Without it, a `*.prompt.txt` is saved instead.

## Run (PowerShell)
```powershell
cd D:\AgenticAI\lca-deepagents\python\m5\sales_assistant\content_builder

# CLI
uv run python content_writer.py "Write a blog post about migrating IBM ACE flows to Kubernetes"
uv run python content_writer.py "Write a LinkedIn post and an X thread about MCP servers"

# LangSmith Studio
uv run langgraph dev
```

## Output
```
research/<slug>.md
blogs/<slug>/post.md + hero.png
linkedin/<slug>/post.md + image.png
tweets/<slug>/thread.md + image.png
```

## Extend
- New content type: add `skills/<name>/SKILL.md` (e.g. newsletter, YouTube script).
- New subagent: add it to `subagents.yaml`; register any new tool in `TOOL_REGISTRY`.
- Change brand: edit `AGENTS.md`.
