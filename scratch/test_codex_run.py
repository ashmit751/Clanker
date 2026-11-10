import asyncio
from app.services.codex_service import codex_service

async def main():
    instruction = (
        "Inspect this project. Change the homepage heading in index.html to 'Clanker IDE is finally working'. "
        "Add a short subtitle underneath it explaining that this project is being edited through Clanker's IDE. "
        "Improve the styling slightly while preserving the existing project's structure."
    )
    res = await codex_service.execute_task(
        workspace_path="C:/Users/win10/Documents/GitHub/clanker-agent-sandbox",
        instruction=instruction,
        timeout_seconds=180
    )
    print("SUCCESS:", res.get("success"))
    print("EXIT CODE:", res.get("exit_code"))
    print("FILES MODIFIED:", res.get("files_modified"))
    print("COMMANDS:", res.get("commands"))
    print("SESSION ID:", res.get("session_id"))
    print("SUMMARY:", (res.get("summary") or "")[:400])
    if res.get("error"):
        print("ERROR:", res.get("error")[:400])

if __name__ == "__main__":
    asyncio.run(main())

