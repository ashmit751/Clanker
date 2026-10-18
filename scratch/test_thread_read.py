import winpty
import time
import socket
import threading

p = winpty.PtyProcess.spawn('powershell.exe')
print('Spawned PID:', p.pid)

output_log = []

def reader():
    while p.isalive():
        try:
            p.fileobj.settimeout(0.1)
            chunk = p.read(4096)
            if chunk:
                output_log.append(chunk)
                print("[READ]", repr(chunk))
        except (socket.timeout, TimeoutError):
            pass
        except Exception as e:
            print("[READ EXCEPTION]", type(e), e)
            break

t = threading.Thread(target=reader, daemon=True)
t.start()

time.sleep(1.0)
print("Sending command...")
p.write('Write-Output "HELLO_WORLD_TEST"\r\n')

time.sleep(2.0)
p.terminate()
print("Total reads:", len(output_log))
print("Combined:", repr("".join(output_log)))
