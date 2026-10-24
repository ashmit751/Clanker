import subprocess

cmd_text = """Write-Output "Step 1"
Write-Output "Step 2"
Write-Output "Step 3"
Write-Output "Step 4"
Finally, I launched the development server using:
npm run dev"""

p = subprocess.run(
    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd_text],
    capture_output=True,
    text=True,
)
print("Returncode:", p.returncode)
print("Stderr:\n" + p.stderr)
