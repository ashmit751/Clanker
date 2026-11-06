js = open("frontend/assets/app.js", encoding="utf-8").readlines()
for idx, line in enumerate(js, 1):
    if "ideState" in line and ("=" in line or "const" in line or "let" in line):
        print(f"Line {idx}: {line.strip()[:100]}")
