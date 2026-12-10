"""Same agent as m2.3_sandbox_agent.py, but running on the local machine.

LocalShellBackend gives the agent file tools + an `execute` shell tool that runs
directly on this host - no container, no isolation. To keep the blast radius
small we point it at a throwaway temp directory that is deleted at the end,
the same way the LangSmith example deletes its sandbox.

Two things bite you here that do not exist in the LangSmith sandbox, so the
system prompt spells both out:

1. The file tools speak *virtual* paths (`/fib.py` -> `{root_dir}/fib.py`) while
   `execute` hands the command string to the real shell verbatim. An agent that
   writes to `/home/user/fib.py` out of Linux-sandbox habit then runs
   `python /home/user/fib.py`, which the Windows shell resolves against the
   drive root and cannot open. Bare relative filenames are the only spelling
   both sides agree on, because `execute` runs with cwd=root_dir.
2. This is the host OS, not a Debian image - `python3` is not a command on
   Windows, so the prompt names the interpreter explicitly.

WARNING: shell commands are NOT confined to root_dir. Only run this with
prompts/models you trust, and prefer the LangSmith sandbox for anything else.
"""

import shutil
import sys
import tempfile
from pathlib import Path

from deepagents import create_deep_agent
from deepagents.backends import LocalShellBackend

from models import model

workdir = Path(tempfile.mkdtemp(prefix="lca-deepagents-lab-"))
print(f"Workdir: {workdir}")

backend = LocalShellBackend(
    root_dir=workdir,
    # Shell commands start with an empty environment otherwise - no PATH means
    # no `python` on the agent's side.
    inherit_env=True,
    timeout=60
)
print(f"Backend id: {backend.id}")

agent = create_deep_agent(
    model=model,
    backend=backend,
    system_prompt=(
        "You are a coding assistant. When asked to run code, write the script "
        "to a file first, then execute it. Show the output in your final answer."
        "\n\n"
        "Required procedure - writing the file is only step 1 of 2:\n"
        "1. Call write_file with a bare relative filename, e.g. `fib.py`.\n"
        "2. Immediately call execute to run it. Never end your turn straight "
        "after a write_file. You have not answered the question until you have "
        "run the script and copied its real output into your reply. Do not "
        "predict or invent the output.\n"
        "\n"
        "Environment rules (this is NOT a Linux sandbox):\n"
        "- The file tools and the shell share one working directory, so bare "
        "relative filenames work in both. Never invent absolute paths like "
        "/home/user/... - the shell cannot see them.\n"
        "- write_file echoes the path back with a leading slash (`/fib.py`). "
        "That slash is display-only. Drop it in shell commands.\n"
        "- Run Python with this exact quoted interpreter path:\n"
        f'  "{sys.executable}" fib.py\n'
        "  `python3` is not a command here, and a bare `python` may be missing."
    ),
)

try:
    result = agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Write a Python script that prints all the running pods in my EKS cluster in namespace kagent, "
                        "save it to ekspod_info.py, and run it."
                    ),
                }
            ]
        }
    )
    print(result["messages"][-1].content)
finally:
    shutil.rmtree(workdir, ignore_errors=True)
