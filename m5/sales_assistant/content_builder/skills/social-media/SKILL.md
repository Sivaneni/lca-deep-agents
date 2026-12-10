---
name: social-media
description: "Write LinkedIn posts and X/Twitter threads with an image. Use when asked for a social post, LinkedIn post, tweet, thread, or to promote a blog post."
---

# Social media playbook

1. **Slug** — reuse the blog slug if promoting an existing post; otherwise make one.
2. **Research** — if `/research/<slug>.md` exists, read it. Otherwise delegate
   to the `researcher` subagent first.
3. **Write for the platform:**
   - **LinkedIn** (`/linkedin/<slug>/post.md`): strong first line (the hook
     shows before "see more"), 150-250 words, short paragraphs, one clear
     takeaway, end with a question, 3-5 hashtags.
   - **X thread** (`/tweets/<slug>/thread.md`): 5-8 tweets, each under 280
     characters, numbered `1/`, `2/`... First tweet is the hook; last tweet is
     the call to action.
4. **Image** — call `generate_social_image(platform="linkedin"|"tweets",
   slug=..., title=..., key_concepts=[...], scene=...)` once per platform
   written. `title` is the hook line (shortened to ≤8 words); `key_concepts` are
   3-5 real names from the post; `scene` is a concrete diagram of the post's
   core idea (components + how they connect), not an abstract background.
5. **Reply** with the file paths and the hook line of each post.
