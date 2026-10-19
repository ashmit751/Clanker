import subprocess, sys

ps_exe = r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
py = sys.executable

# Case 1: Quoted without &
cmd = f'"{py}" -c "import sys; sys.exit(42)"'
ps_cmd = f"{cmd} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }}"
p1 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd], capture_output=True, text=True)
print("p1 (quoted without &):", p1.returncode, "stdout:", repr(p1.stdout[:40]))

# Case 2: Quoted with &
cmd_amp = f'& {cmd}'
ps_cmd_amp = f"{cmd_amp} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }}"
p2 = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd_amp], capture_output=True, text=True)
print("p2 (quoted with &):", p2.returncode)
