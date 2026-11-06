import re

exe_path = r'C:\Users\win10\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe'
with open(exe_path, 'rb') as f:
    data = f.read()

# search for localhost
urls = set()
for m in re.finditer(rb'http://(localhost|127\.0\.0\.1):[0-9]+[^\s"\x00]*', data):
    urls.add(m.group(0).decode('latin1'))
print('Found URLs:', urls)

# search for provider / endpoint config
keys = set()
for m in re.finditer(rb'[a-zA-Z0-9_]{3,30}_url', data):
    keys.add(m.group(0).decode('latin1'))
print('Found URL keys:', keys)

