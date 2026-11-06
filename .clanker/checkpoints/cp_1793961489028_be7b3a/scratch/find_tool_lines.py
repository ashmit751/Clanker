content = open("app/ai/tools.py", encoding="utf-8").readlines()
for idx, line in enumerate(content, 1):
    if "@registry.register(" in line:
        tool_name = content[idx].strip().strip('"').strip("'").strip(",")
        print(f"Line {idx}: {tool_name}")
