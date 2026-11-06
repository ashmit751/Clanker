import base64
import subprocess

script = '''Write-Output "Don't stop: (parentheses), [brackets], 'quotes', `backticks`" ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE } elseif (-not $?) { exit 1 }'''
enc = base64.b64encode(script.encode('utf-16le')).decode('ascii')
p = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', enc], capture_output=True, text=True)
print('Exit:', p.returncode)
print('Out:', p.stdout.strip())
print('Err:', p.stderr.strip())
