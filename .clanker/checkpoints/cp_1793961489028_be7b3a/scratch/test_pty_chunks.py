import winpty
import time

p = winpty.PtyProcess.spawn('powershell.exe')
time.sleep(1.0)
print('Initial read:', repr(p.read()[:80]))
p.write('echo HELLO_FROM_CONPTY\r\n')
for i in range(10):
    time.sleep(0.3)
    chunk = p.read()
    if chunk:
        print(f'Chunk {i}:', repr(chunk))
p.terminate()
