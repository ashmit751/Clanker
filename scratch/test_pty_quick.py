import winpty
import time

p = winpty.PtyProcess.spawn('powershell.exe')
print('spawned, pid:', p.pid)
time.sleep(1.0)
out1 = p.read()
print('Initial out:', repr(out1))
p.write('Write-Output "INTERACTIVE_PTY_VERIFIED_12345"\r\n')
time.sleep(1.0)
out2 = p.read()
print('After write:', repr(out2))
p.terminate()
