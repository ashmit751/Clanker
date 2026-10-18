"""
Phase 0 Regression Test: Reproduce the observed PowerShell separator failure.
Command: cd portfolio && npm install react-dom && npm install --save-dev react-scripts && npm audit fix --force && npm start
Observed Error: The token '&&' is not a valid statement separator in this version.
"""
import subprocess
import shutil
import sys

def test_powershell_51_ampersand_failure():
    ps_exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    print(f"[AUDIT] Testing shell executable: {ps_exe}")
    
    # 1. Detect PowerShell version
    ver_proc = subprocess.run([ps_exe, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True)
    ps_version = ver_proc.stdout.strip()
    print(f"[AUDIT] Detected PowerShell version: {ps_version}")
    
    # 2. Execute the failing compound command with '&&' in PowerShell 5.1
    compound_cmd = "echo step1 && echo step2"
    cmd_proc = subprocess.run([ps_exe, "-NoProfile", "-Command", compound_cmd], capture_output=True, text=True)
    
    print(f"[AUDIT] Exit Code: {cmd_proc.returncode}")
    print(f"[AUDIT] Stderr: {repr(cmd_proc.stderr.strip())}")
    
    # In Windows PowerShell 5.1, '&&' fails with parser error
    if ps_version.startswith("5."):
        assert cmd_proc.returncode != 0, "PowerShell 5.1 should fail on '&&'"
        assert "is not a valid statement separator" in cmd_proc.stderr or "The token '&&'" in cmd_proc.stderr, (
            f"Expected statement separator error, got: {cmd_proc.stderr}"
        )
        print("[REPRODUCED] Successfully reproduced exact error in PowerShell 5.1:")
        print(f"  -> {cmd_proc.stderr.strip()}")
    else:
        print(f"[NOTE] PowerShell version {ps_version} is >= 7, which supports '&&'.")

if __name__ == "__main__":
    test_powershell_51_ampersand_failure()
