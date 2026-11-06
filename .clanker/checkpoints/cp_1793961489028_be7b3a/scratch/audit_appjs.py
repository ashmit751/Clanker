import re

js = open("frontend/assets/app.js", encoding="utf-8").read()
print("app.js total lines:", len(js.splitlines()), "total bytes:", len(js))

ide_funcs = re.findall(r'(?:function\s+([a-zA-Z0-9_]*[Ii]de[a-zA-Z0-9_]*|[a-zA-Z0-9_]*[Ww]orkspace[a-zA-Z0-9_]*|[a-zA-Z0-9_]*[Ff]ile[a-zA-Z0-9_]*|[a-zA-Z0-9_]*[Gg]it[a-zA-Z0-9_]*)\s*\()', js)
print("IDE/Workspace/Git functions:", sorted(set(ide_funcs)))

# Check state variables
state_vars = re.findall(r'(?:let|const|var)\s+([a-zA-Z0-9_]*ide[a-zA-Z0-9_]*|[a-zA-Z0-9_]*workspace[a-zA-Z0-9_]*|[a-zA-Z0-9_]*monaco[a-zA-Z0-9_]*)\s*=', js, re.IGNORECASE)
print("State variables:", sorted(set(state_vars)))
