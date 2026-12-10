# """Resume a LangGraph thread that is paused on a human-in-the-loop approval.

# Finds the paused thread on the local `langgraph dev` server, shows each pending
# tool call, asks you to approve / edit / reject it, and sends the decision in the
# shape HumanInTheLoopMiddleware expects:

#     {"<interrupt_id>": {"decisions": [{"type": "approve"}, ...]}}

# It then waits for the run and, if the agent pauses again (e.g. web-navigator asks
# before every click), prompts for the next approval, until the run finishes.

# Usage (from the python/ directory):
#     uv run python m5/resume.py                     # newest paused thread
#     uv run python m5/resume.py --thread <id>       # a specific thread
#     uv run python m5/resume.py --url http://127.0.0.1:2024
# """

# from __future__ import annotations

# import argparse
# import asyncio
# import json
# import sys

# from langgraph_sdk import get_client

# DEFAULT_URL = "http://127.0.0.1:2024"


# def _pending_interrupts(state: dict) -> list[dict]:
#     """All interrupts waiting for an answer in a thread state."""
#     found = []
#     for task in state.get("tasks") or []:
#         found.extend(task.get("interrupts") or [])
#     # Some server versions also surface them at the top level; de-duplicate by id.
#     seen = {i.get("id") for i in found}
#     for i in state.get("interrupts") or []:
#         if i.get("id") not in seen:
#             found.append(i)
#     return found


# def _ask(prompt: str, choices: list[str]) -> str:
#     keys = {c[0]: c for c in choices}
#     label = " / ".join(f"[{c[0]}]{c[1:]}" for c in choices)
#     while True:
#         ans = input(f"{prompt} {label}: ").strip().lower()
#         if ans in keys:
#             return keys[ans]
#         if ans in choices:
#             return ans
#         print(f"  Please type one of: {', '.join(keys)}")


# def _decide(action: dict, allowed: list[str]) -> dict:
#     """Prompt for one action request and return a HITL decision dict."""
#     name = action.get("name", "?")
#     args = action.get("args", {})
#     print(f"\n  Tool: {name}")
#     print("  Args:")
#     for line in json.dumps(args, indent=2, ensure_ascii=False).splitlines():
#         print(f"    {line}")

#     # The middleware only accepts approve / edit / reject; offer what's allowed.
#     choices = [c for c in ("approve", "edit", "reject") if c in allowed] or ["approve", "reject"]
#     choice = _ask("  Decision?", choices)

#     if choice == "approve":
#         return {"type": "approve"}
#     if choice == "reject":
#         msg = input("  Reason to tell the agent (optional): ").strip()
#         return {"type": "reject", "message": msg} if msg else {"type": "reject"}

#     # edit: let the user change any argument; blank keeps the current value.
#     new_args = dict(args)
#     print("  Enter new values (blank = keep). Values are parsed as JSON when possible.")
#     for key, val in args.items():
#         raw = input(f"    {key} [{json.dumps(val, ensure_ascii=False)[:60]}]: ")
#         if raw.strip():
#             try:
#                 new_args[key] = json.loads(raw)
#             except json.JSONDecodeError:
#                 new_args[key] = raw
#     return {"type": "edit", "edited_action": {"name": name, "args": new_args}}


# def _build_resume(interrupts: list[dict]) -> dict:
#     """Ask about every pending interrupt; return the resume map keyed by interrupt id."""
#     resume = {}
#     for intr in interrupts:
#         value = intr.get("value") or {}
#         requests = value.get("action_requests")
#         if not requests:
#             # Not a HumanInTheLoopMiddleware interrupt; let the user answer free-form.
#             print(f"\nInterrupt {intr.get('id')} (not a tool approval):")
#             print(json.dumps(value, indent=2, ensure_ascii=False))
#             raw = input("Resume value (JSON or text): ")
#             try:
#                 resume[intr["id"]] = json.loads(raw)
#             except json.JSONDecodeError:
#                 resume[intr["id"]] = raw
#             continue

#         configs = {c.get("action_name"): c.get("allowed_decisions", []) for c in value.get("review_configs", [])}
#         print(f"\nApproval needed ({len(requests)} action{'s' if len(requests) != 1 else ''}):")
#         decisions = [_decide(a, configs.get(a.get("name"), [])) for a in requests]
#         resume[intr["id"]] = {"decisions": decisions}
#     return resume


# async def _find_thread(client, thread_id: str | None) -> dict:
#     if thread_id:
#         return await client.threads.get(thread_id)
#     threads = await client.threads.search(status="interrupted", limit=1, sort_by="updated_at", sort_order="desc")
#     if not threads:
#         sys.exit("No paused (interrupted) threads found. Pass --thread <id> to pick one explicitly.")
#     return threads[0]


# async def main() -> None:
#     parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
#     parser.add_argument("--thread", help="thread id (default: newest interrupted thread)")
#     parser.add_argument("--url", default=DEFAULT_URL, help=f"LangGraph server URL (default {DEFAULT_URL})")
#     parser.add_argument("--assistant", help="assistant / graph id (default: taken from the thread, else 'agent')")
#     args = parser.parse_args()

#     client = get_client(url=args.url)
#     thread = await _find_thread(client, args.thread)
#     tid = thread["thread_id"]
#     assistant = args.assistant or (thread.get("metadata") or {}).get("graph_id") or "agent"
#     print(f"Thread {tid}  (status: {thread['status']}, assistant: {assistant})")

#     if thread["status"] == "error":
#         print(
#             "This thread is in an error state. If a resume failed here before, the bad\n"
#             "reply may be stuck on the paused step - start a new thread instead."
#         )

#     while True:
#         state = await client.threads.get_state(tid)
#         interrupts = _pending_interrupts(state)
#         if not interrupts:
#             msgs = (state.get("values") or {}).get("messages") or []
#             if msgs:
#                 last = msgs[-1]
#                 content = last.get("content")
#                 if isinstance(content, list):
#                     content = "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
#                 print(f"\nNo pending approvals. Last message ({last.get('type')}):\n{content}")
#             else:
#                 print("\nNo pending approvals.")
#             return

#         resume = _build_resume(interrupts)
#         print("\nResuming ...")
#         run = await client.runs.create(tid, assistant, command={"resume": resume})
#         await client.runs.join(tid, run["run_id"])
#         run = await client.runs.get(tid, run["run_id"])
#         if run["status"] == "error":
#             sys.exit(f"Run {run['run_id']} failed. Check the langgraph dev terminal for the traceback.")
#         print(f"Run {run['run_id']} -> {run['status']}")


# if __name__ == "__main__":
#     try:
#         asyncio.run(main())
#     except KeyboardInterrupt:
#         print("\nCancelled - nothing was sent for the current prompt.")
import asyncio
from langgraph_sdk import get_client

async def main():
    c = get_client(url="http://127.0.0.1:2024")
    out = await c.runs.wait(
        "01a09b7f-b2a2-79a2-99f5-960945205e93",
        "fe096781-5601-53d2-b2f6-0d3403f7e9ca",
        command={"resume": {"decisions": [{"type": "approve"}]}},
    )
    print(out)

asyncio.run(main())