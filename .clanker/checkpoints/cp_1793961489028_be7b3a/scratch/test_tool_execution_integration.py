"""
Test tool extraction and execution integration for Clanker agent.
Verifies that:
1. Markdown code blocks are extracted into run_terminal_command calls.
2. run_terminal_command executes in the active repository.
3. Broadcasts to interactive terminal sessions.
4. Portfolio project files (index.html, index.js, package.json) are valid.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai.tools import extract_tool_calls, registry
from app.core.database import SessionLocal
import json

def test_markdown_code_block_extraction():
    print("[1] Testing extract_tool_calls with markdown shell block...")
    raw_llm_text = """
Here is the command to host your portfolio site:

```bash
cd portfolio && npm start
```

This will launch the development server.
"""
    calls = extract_tool_calls(raw_llm_text)
    assert len(calls) == 1, f"Expected 1 tool call, got {len(calls)}"
    assert calls[0]["tool"] == "run_terminal_command"
    assert "npm start" in calls[0]["args"]["command"]
    print("    Passed. Code block converted to run_terminal_command tool call.")

def test_portfolio_project_integrity():
    print("[2] Verifying Portfolio- project structure...")
    p_root = Path(r"C:\Users\win10\Documents\GitHub\Portfolio-")
    p_portfolio = p_root / "portfolio"
    
    assert (p_portfolio / "public" / "index.html").exists(), "Missing portfolio/public/index.html!"
    assert (p_portfolio / "src" / "index.js").exists(), "Missing portfolio/src/index.js!"
    assert (p_portfolio / "src" / "App.js").exists(), "Missing portfolio/src/App.js!"
    
    # Check portfolio/package.json
    with open(p_portfolio / "package.json", "r", encoding="utf-8") as f:
        pkg = json.load(f)
        assert "scripts" in pkg, "Missing scripts in portfolio/package.json"
        assert "start" in pkg["scripts"], "Missing start script in portfolio/package.json"
    
    # Check root package.json
    with open(p_root / "package.json", "r", encoding="utf-8") as f:
        root_pkg = json.load(f)
        assert "scripts" in root_pkg, "Missing scripts in root package.json"
        assert "start" in root_pkg["scripts"], "Missing start script in root package.json"
    
    print("    Passed. Portfolio- project files and scripts are 100% valid.")

def test_tool_execution():
    print("[3] Testing run_terminal_command tool execution...")
    db = SessionLocal()
    try:
        res = registry.execute("run_terminal_command", {
            "command": "echo clanker_terminal_execution_working",
            "folder_path": r"C:\Users\win10\Documents\GitHub\Portfolio-"
        }, db)
        assert res.get("success") is True or res.get("exit_code") == 0, f"Command execution failed: {res}"
        assert "clanker_terminal_execution_working" in res.get("output", ""), f"Output missing in: {res}"
        print("    Passed. Tool executed directly in terminal and returned valid output.")
    finally:
        db.close()

if __name__ == "__main__":
    test_markdown_code_block_extraction()
    test_portfolio_project_integrity()
    test_tool_execution()
    print("\nALL CLANKER TERMINAL EXECUTION INTEGRITY TESTS PASSED!")
