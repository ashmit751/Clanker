import subprocess, shutil

ps_exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

# Test 1: Native cmdlet error
cmd1 = "Get-Item 'C:\\non_existent_path_123'"
ps_cmd1 = f"{cmd1} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }} elseif (-not $?) {{ exit 1 }}"
p1 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd1], capture_output=True, text=True)
print("Test 1 (native cmdlet failure): exit code =", p1.returncode)

# Test 2: External executable non-zero exit code (e.g. exit 42)
cmd2 = 'python -c "import sys; sys.exit(42)"'
ps_cmd2 = f"{cmd2} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }} elseif (-not $?) {{ exit 1 }}"
p2 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd2], capture_output=True, text=True)
print("Test 2 (external exit 42): exit code =", p2.returncode)

# Test 3: Quoted executable path with spaces
import sys
cmd3 = f'& "{sys.executable}" -c "import sys; sys.exit(7)"'
ps_cmd3 = f"{cmd3} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }} elseif (-not $?) {{ exit 1 }}"
p3 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd3], capture_output=True, text=True)
print("Test 3 (quoted path exit 7): exit code =", p3.returncode)

# Test 4: Successful command
cmd4 = 'Write-Output "SUCCESS_TEST"'
ps_cmd4 = f"{cmd4} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }} elseif (-not $?) {{ exit 1 }}"
p4 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd4], capture_output=True, text=True)
print("Test 4 (success): exit code =", p4.returncode, "stdout =", p4.stdout.strip())
