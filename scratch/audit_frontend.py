import re

html = open("frontend/index.html", encoding="utf-8").read()
print("HTML Size:", len(html))

# Find nav items / tabs
navs = re.findall(r'data-view=["\']([^"\']+)["\']', html)
print("Data views found in HTML:", navs)

# Find IDE container and main IDs
ide_ids = re.findall(r'id=["\']([a-zA-Z0-9_-]*(?:ide|code|workspace|editor|terminal|tree|git|monaco)[a-zA-Z0-9_-]*)["\']', html, re.IGNORECASE)
print("IDE-related IDs found in HTML:", sorted(set(ide_ids)))

# Check external scripts (e.g. Monaco)
scripts = re.findall(r'<script[^>]*src=["\']([^"\']+)["\']', html)
print("External scripts in index.html:", scripts)
