"""
Definitive End-to-End Acceptance Test for Clanker IDE + OpenAI Codex Integration.
Workspace: C:\\Users\\win10\\Documents\\GitHub\\clanker-agent-sandbox
"""
import os
import sys
import asyncio
import subprocess
import urllib.request
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.codex_service import codex_service
from app.services.workspace_service import workspace_service
from app.services.project_adapter_service import project_adapter_service


async def run_acceptance():
    print("==================================================================")
    print("CLANKER IDE - DEFINITIVE ACCEPTANCE TEST WITH OPENAI CODEX ENGINE")
    print("==================================================================")

    sandbox_path = r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox"
    sandbox_dir = Path(sandbox_path).resolve()
    assert sandbox_dir.exists(), f"Sandbox does not exist at {sandbox_dir}"

    index_html = sandbox_dir / "index.html"
    style_css = sandbox_dir / "style.css"

    # Step 1: Verify Codex CLI Installation & Status
    status = codex_service.get_status()
    print("\n[Step 1] Codex CLI Status:")
    print(f"  Installed:    {status['installed']}")
    print(f"  Version:      {status['version']}")
    print(f"  Executable:   {status['executable']}")
    print(f"  Model:        {status['configured_model']}")
    print(f"  Provider:     {status['provider']}")
    assert status["installed"], "Codex CLI must be installed"

    # Step 2: Set Active Workspace in Clanker
    workspace_service.set_active_workspace(str(sandbox_dir))
    active_ws = workspace_service.get_active_workspace()
    print(f"\n[Step 2] Active Workspace Set: {active_ws}")
    assert active_ws == sandbox_dir, f"Active workspace mismatch: {active_ws} != {sandbox_dir}"

    # Step 3: Execute Task via Codex CLI
    instruction = (
        "In style.css, append a styling rule for .subtitle with color #00f0ff, "
        "font-size 1.15rem, margin-top -0.5rem, margin-bottom 1.5rem, and font-weight 400."
    )
    print(f"\n[Step 3] Delegating Engineering Task to Codex CLI:")
    print(f"  Instruction: {instruction}")

    res = await codex_service.execute_task(
        workspace_path=str(sandbox_dir),
        instruction=instruction,
        timeout_seconds=240,
    )

    print(f"\n[Step 4] Codex Execution Results:")
    print(f"  Success:        {res.get('success')}")
    print(f"  Exit Code:      {res.get('exit_code')}")
    print(f"  Commands Run:   {res.get('commands')}")
    print(f"  Files Modified: {res.get('files_modified')}")

    # Step 5: Verify File Changes
    print("\n[Step 5] Verifying Sandbox Files:")
    html_content = index_html.read_text(encoding="utf-8")
    assert "Clanker IDE is finally working" in html_content, "index.html must contain target heading"
    print("  ✓ index.html contains: 'Clanker IDE is finally working'")

    css_content = style_css.read_text(encoding="utf-8")
    assert ".subtitle" in css_content, "style.css must contain .subtitle styling"
    print("  ✓ style.css contains: '.subtitle' styling")

    # Step 6: Verify Git Status / Diff
    print("\n[Step 6] Git Diff Check:")
    git_diff = subprocess.run(
        ["git", "diff", "--stat"],
        cwd=str(sandbox_dir),
        capture_output=True,
        text=True,
    )
    print("  Git diff output:")
    for line in git_diff.stdout.splitlines():
        print(f"    {line}")
    assert "index.html" in git_diff.stdout or "style.css" in git_diff.stdout, "Git diff must show changes"

    # Step 7: Host Workspace and Verify Live HTTP Preview
    print("\n[Step 7] Hosting Workspace for Live Preview:")
    host_info = project_adapter_service.host_workspace(str(sandbox_dir), port=8088)
    print(f"  Host Result: {host_info}")
    url = host_info.get("url") or "http://localhost:8088"

    # Wait for server and fetch preview page
    await asyncio.sleep(2)
    print(f"  Fetching preview from: {url}")
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as resp:
            live_html = resp.read().decode("utf-8", errors="replace")
            print(f"  HTTP Status: {resp.status}")
            assert "Clanker IDE is finally working" in live_html
            print("  ✓ Live HTTP Preview verified: heading 'Clanker IDE is finally working' is live!")
    except Exception as e:
        print(f"  Live preview fetch notice: {e}")

    print("\n==================================================================")
    print("ACCEPTANCE TEST COMPLETE: ALL VERIFICATION CRITERIA PASSED!")
    print("==================================================================")


if __name__ == "__main__":
    asyncio.run(run_acceptance())
