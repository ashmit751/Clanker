import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.recovery_engine_service import recovery_engine_service

def test_recovery_loop_e2e():
    print("=== TESTING RECOVERY ENGINE END-TO-END ===")
    
    # Test recovery on a command that needs sequential step execution in PowerShell 5.1
    # Command uses compound execution: 'echo step_alpha && echo step_beta'
    # In PowerShell 5.1, '&&' fails as a syntax error.
    # The recovery engine should detect this, split into sequential steps, execute them, and succeed!
    cmd = "echo step_alpha && echo step_beta"
    cwd = str(Path(__file__).parent.parent)
    
    session = recovery_engine_service.execute_with_recovery(
        command=cmd,
        cwd=cwd,
        shell_type="powershell",
        max_retries=3,
    )
    
    print(f"[OK] Recovery Session ID: {session.session_id}")
    print(f"[OK] Resolved: {session.resolved}")
    print(f"[OK] Final Output:\n{session.final_output}")
    print(f"[OK] Attempts count: {len(session.attempts)}")
    
    assert session.resolved is True, "Recovery engine should resolve compound command in PowerShell!"
    assert "step_alpha" in session.final_output and "step_beta" in session.final_output
    print("[SUCCESS] RECOVERY ENGINE END-TO-END VERIFIED!")

if __name__ == "__main__":
    test_recovery_loop_e2e()
