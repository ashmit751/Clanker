import re

content = open("app/ai/tools.py", encoding="utf-8").read()
tools = re.findall(r'@registry\.register\(\s*["\']([^"\']+)["\']', content)
print("Registered tools count:", len(tools))
for t in tools:
    print("-", t)
