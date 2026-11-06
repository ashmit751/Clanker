import re

with open("frontend/assets/app.js", encoding="utf-8") as f:
    text = f.read()

calls = set(re.findall(r"[\'\"`](/api/workspace/[^\'\"`?]+)", text))
print("Frontend endpoints used in app.js:")
for c in sorted(calls):
    print("  ", c)

with open("app/routes/workspace_routes.py", encoding="utf-8") as f:
    rtext = f.read()

routes = set(re.findall(r'@router\.(?:get|post|delete|put|websocket)\([\'\"]([^\'\"]+)', rtext))
full_routes = set()
for r in routes:
    normalized = "/api/workspace" + ("" if r == "/" else r if r.startswith("/") else "/" + r)
    full_routes.add(normalized)

print("\nBackend routes in workspace_routes.py:")
for r in sorted(full_routes):
    print("  ", r)

print("\nDiscrepancies (Called in frontend but missing in backend):")
for c in sorted(calls):
    # Check if exact match or parameterized match
    # e.g. /api/workspace/terminal/session/${sessionId}/ws
    base_c = re.sub(r"\$\{[^}]+\}", "{session_id}", c)
    base_c = re.sub(r"/[a-zA-Z0-9_-]+$", "/{session_id}", base_c) if "session" in base_c and not base_c.endswith("create") and not base_c.endswith("sessions") else base_c
    matched = False
    for r in full_routes:
        pattern = "^" + re.sub(r"\{[^}]+\}", "[^/]+", r) + "$"
        if re.match(pattern, c) or re.match(pattern, base_c):
            matched = True
            break
    if not matched:
        print(f"  MISSING ROUTE: {c}")
