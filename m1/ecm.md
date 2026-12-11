Design it so the LLM never sees the password. Anything in the prompt, a tool argument or a page snapshot gets sent to the model. So the sign-in should happen in ordinary Python code, and the agent should only receive a browser session that's already signed in.

**Recommended: sign in with a script, then hand the session to the MCP browser.**

**1. Store the password in Windows Credential Manager** (run once; the password is typed hidden):

```bash
uv add keyring playwright
uv run python -c "import keyring, getpass; keyring.set_password('ecm', 'c7x8g7', getpass.getpass('ECM password: '))"
```

**2. `m1/ecm_login.py`.** It signs in without any LLM involved and saves the session cookies:

```python
import asyncio, keyring
from playwright.async_api import async_playwright

URL = "https://cilwpsax0001.sys.cigna.com:9443/CfEnrollmentMonitor/login.jsp"
USER = "c7x8g7"
STATE = r"C:\Users\c7x8g7\.ecm\state.json"

async def main():
    pwd = keyring.get_password("ecm", USER)
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        ctx = await browser.new_context(ignore_https_errors=True)
        page = await ctx.new_page()
        await page.goto(URL)
        await page.fill("input[name=j_username]", USER)
        await page.fill("input[name=j_password]", pwd)
        await page.click("input[type=submit]")
        await page.wait_for_load_state("networkidle")
        if "login" in page.url.lower():
            raise SystemExit("Login failed")
        await ctx.storage_state(path=STATE)
        await browser.close()
    print("Session saved")

asyncio.run(main())
```

**3. Start the MCP browser with that session.** In `m1.6_agent_mcp.py`:

```python
"args": [
    "-y", "@playwright/mcp@latest",
    "--browser", "msedge",
    "--executable-path", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "--isolated",
    "--storage-state", r"C:\Users\c7x8g7\.ecm\state.json",
    "--ignore-https-errors",
],
```

**4. Run them in order:**

```bash
mkdir -p ~/.ecm
uv run python m1/ecm_login.py
uv run python m1/m1.6_agent_mcp.py
```

Your prompt then becomes something like "Open the Enrollment Monitor home page and…", with no credentials in it.

**Simpler alternative:** add `"--user-data-dir", r"C:\Users\c7x8g7\pw-profile"` and sign in by hand once in the browser window that opens. Later runs reuse that session.

**Things to watch:**

- **`state.json` is effectively a sign-in token.** Keep it out of the repo (`echo ".ecm/" >> .gitignore`), and delete it when you're done.

```python
import asyncio
import shutil
from deepagents import create_deep_agent
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from models import model

NPX = shutil.which("npx") or "npx.cmd"

client = MultiServerMCPClient({
    "playwright": {
        "command": NPX,
        "transport": "stdio",
        "args": [
            "-y",
            "--registry", "https://cigna.jfrog.io/artifactory/api/npm/npm-mcp-restricted-repos",
            "@playwright/mcp@latest",
            "--browser", "chrome",
            "--executable-path", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "--isolated",
            "--storage-state", r"C:\Users\c7x8g7\.ecm\state.json",
            "--ignore-https-errors",
        ],
    }
})


async def main():
    async with client.session("playwright") as session:
        tools = await load_mcp_tools(session)
        print(f"\nplaywright: {len(tools)} tool(s)")

        agent = create_deep_agent(
            model=model,
            tools=tools,
            system_prompt=(
                "The browser is already signed in. Never ask for credentials. "
                "If you land on a login page, stop and reply 'SESSION EXPIRED'."
            ),
        )
        result = await agent.ainvoke({
            "messages": [{
                "role": "user",
                "content": "Open https://cilwpsax0001.sys.cigna.com:9443/CfEnrollmentMonitor/ and summarise the home page",
            }]
        })
        print(result["messages"][-1].text)


if __name__ == "__main__":
    asyncio.run(main())
```
- **Your agent clicked through the SSL warning on its own.** An agent that decides to bypass security warnings is a habit to avoid. Allow it explicitly with `--ignore-https-errors` for this internal host only, or ask IT for the internal CA certificate.
- **Page content still reaches the LLM.** Enrollment and claims screens may show member data, so check with your team that this app and this model are approved for that before going past the login page.
- **The `npm install` error is harmless.** There's no `package.json` because this is a Python project, so you don't need to run `npm install` here. `npx` handles the download by itself.
