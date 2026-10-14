import re

html = open("frontend/index.html", encoding="utf-8").read()

# Find all page divs
pages = re.findall(r'<div[^>]*class=["\'][^"\']*page[^"\']*["\'][^>]*id=["\']([^"\']+)["\']', html)
print("Page IDs:", pages)

# Find nav buttons
nav_btns = re.findall(r'<button[^>]*id=["\'](nav-[^"\']+)["\'][^>]*>(.*?)</button>', html, re.DOTALL)
for n_id, content in nav_btns:
    clean_text = re.sub(r'<[^>]+>', '', content).strip()
    print(f"Nav Button: {n_id} -> '{clean_text}'")
