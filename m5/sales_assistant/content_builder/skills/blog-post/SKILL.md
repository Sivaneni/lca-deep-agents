---
name: blog-post
description: "Write a long-form blog post (900-1500 words) with research and a hero image. Use when asked for a blog post, article, tutorial, or deep-dive."
---

# Blog post playbook

Keep a todo list so progress is visible.

1. **Pick the slug** (see AGENTS.md rules).
2. **Research** — call `task` with the `researcher` subagent. Tell it the topic,
   the angle, and to save notes to `/research/<slug>.md`. Wait for its summary.
3. **Read** `/research/<slug>.md` for the facts and source URLs.
4. **Outline** — H1 title, a 2-3 sentence hook, 3-5 H2 sections, a
   "Key takeaways" bullet list, and a "Sources" list.
5. **Draft** the full post following the brand voice. Include at least one
   code block or architecture sketch when the topic is technical.
6. **Save** with `write_file("/blogs/<slug>/post.md", ...)`.
7. **Hero image** — re-read the saved post, then call
   `generate_cover(slug=..., title=..., key_concepts=[...], scene=...)`:
   - `title`: the post's H1.
   - `key_concepts`: 3-5 real component/technique names taken from the H2
     sections (e.g. "PagedAttention", "Firecracker microVM"), 1-3 words each.
   - `scene`: a concrete diagram-like picture of the post's core idea — what
     boxes exist and how data/requests flow between them. Never "abstract tech
     background".
8. **Reply** with the title, the file paths, and a 2-line summary.
