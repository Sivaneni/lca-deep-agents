"""Same agent as m2.3_sales_agent.py, but running on the local machine.

LocalShellBackend swaps the LangSmith sandbox for file tools + an `execute`
shell tool that runs directly on this host - no container, no isolation. We
point it at a throwaway temp directory that is deleted at the end, the same way
the LangSmith example deletes its sandbox.

Differences from the sandbox version, all of them consequences of "this is your
real machine, not a disposable Debian image":

1. Paths. The file tools speak *virtual* paths (`/chinook.db` maps to
   `{root_dir}/chinook.db`) while `execute` hands the command string to the real
   shell verbatim. An agent that runs `sqlite3.connect("/chinook.db")` out of
   Linux-sandbox habit gets a path resolved against the drive root instead. Bare
   relative filenames are the only spelling both sides agree on, because
   `execute` runs with cwd=root_dir.
2. No pip. The sandbox version tells the agent to install what it needs; here
   that would mutate your project venv for real, so the prompt forbids it and
   states what is already available instead.
3. `python3` is not a command on Windows, so the prompt names the interpreter.
4. matplotlib gets MPLBACKEND=Agg - there is no display to draw into, and
   without it a GUI backend can hang the subprocess until the timeout.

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

DB_PATH = Path(__file__).resolve().parent / "chinook.db"
OUT_PATH = Path(__file__).resolve().parent / "genre_revenue.png"

workdir = Path(tempfile.mkdtemp(prefix="lca-deepagents-lab-"))
print(f"Workdir: {workdir}")

backend = LocalShellBackend(
    root_dir=workdir,
    # Shell commands start with an empty environment otherwise - no PATH means
    # no interpreter on the agent's side. Agg keeps matplotlib headless.
    inherit_env=True,
    env={"MPLBACKEND": "Agg"},
    # Chart scripts are slower than `print(fib)`; give them room.
    timeout=180,
)
print(f"Backend id: {backend.id}")

# Same shape as the sandbox upload, minus the network round trip.
upload_results = backend.upload_files([("chinook.db", DB_PATH.read_bytes())])

for upload_result in upload_results:
    if upload_result.error:
        raise RuntimeError(f"Failed to upload {upload_result.path}: {upload_result.error}")

agent = create_deep_agent(
    model=model,
    backend=backend,
    system_prompt=(
        "You are a sales data analyst with access to the Chinook music store "
        "database. Use sqlite3 and matplotlib to answer questions with charts."
        "\n\n"
        "Required procedure - writing the script is only step 1 of 2:\n"
        "1. Call write_file with a bare relative filename, e.g. `chart.py`.\n"
        "2. Immediately call execute to run it, then confirm the output file "
        "exists. Never end your turn straight after a write_file. You have not "
        "answered the question until you have run the script and reported its "
        "real output. Do not predict or invent the output.\n"
        "\n"
        "Environment rules (this is NOT a Linux sandbox):\n"
        "- The file tools and the shell share one working directory, so bare "
        "relative filenames work in both. The database is `chinook.db` in that "
        "directory. Never invent absolute paths like /chinook.db or "
        "/home/user/... - the shell cannot see them.\n"
        "- write_file echoes the path back with a leading slash (`/chart.py`). "
        "That slash is display-only. Drop it in shell commands and in the "
        "paths inside your Python code.\n"
        "- Do NOT run pip. This is a real machine, not a disposable sandbox. "
        "sqlite3 and matplotlib are already installed; if something else is "
        "missing, say so instead of installing it.\n"
        "- Run Python with this exact quoted interpreter path:\n"
        f'  "{sys.executable}" chart.py\n'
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
                        "Query the Chinook database (chinook.db, in your working "
                        "directory) to get total revenue by genre. Create a clean "
                        "donut chart showing each genre's share of total sales "
                        "revenue. Group any genres that individually account for "
                        "less than 3% of total revenue into a single 'Other' "
                        "slice. Label each slice with the genre name and percentage. "
                        "Use a visually distinct color palette, leave a white center hole, "
                        "and make sure no labels overlap with each other or with the title. "
                        "Add enough top padding so the title is fully visible. "
                        "Save the chart to genre_revenue.png."
                    ),
                }
            ]
        }
    )
    print(result["messages"][-1].content)

    # Copy the chart out of the temp dir before the finally block deletes it.
    download_result = backend.download_files(["genre_revenue.png"])[0]
    if download_result.error:
        print(f"No chart to retrieve: {download_result.error}")
    else:
        OUT_PATH.write_bytes(download_result.content)
        print(f"Chart saved to {OUT_PATH}")

finally:
    shutil.rmtree(workdir, ignore_errors=True)
