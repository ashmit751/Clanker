import re
content = open('app/services/workspace_service.py', encoding='utf-8').read()
matches = re.findall(r'[a-zA-Z]:\\[^"\'\)\s]+', content)
print("Hardcoded paths in workspace_service.py:", set(matches))
