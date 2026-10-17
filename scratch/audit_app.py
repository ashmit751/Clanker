import re
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')

def audit():
    print("=== CLANKER REPOSITORY AUDIT ===")
    
    # 1. Frontend Pages
    with open("frontend/index.html", "r", encoding="utf-8") as f:
        html = f.read()
    page_ids = re.findall(r'id=["\'](page-[^"\']+)["\']', html)
    print("Detected Pages in index.html:", page_ids)
    
    # Look for page-ide block in index.html
    ide_start = html.find('id="page-ide"')
    if ide_start != -1:
        ide_end = html.find('<div class="page', ide_start + 1)
        if ide_end == -1:
            ide_end = html.find('</main>', ide_start)
        ide_html = html[ide_start:ide_end]
        print(f"\n--- PAGE-IDE HTML (length {len(ide_html)} chars) ---")
        # Find all element IDs inside page-ide
        ide_ids = re.findall(r'id=["\']([^"\']+)["\']', ide_html)
        print("Element IDs inside page-ide:", ide_ids)
        
    # Check external scripts / stylesheets in index.html
    scripts = re.findall(r'<script[^>]*src=["\']([^"\']+)["\']', html)
    styles = re.findall(r'<link[^>]*href=["\']([^"\']+)["\']', html)
    print("Scripts loaded:", scripts)
    print("Styles loaded:", styles)
    
    # 2. Check app.js functions related to IDE
    with open("frontend/assets/app.js", "r", encoding="utf-8") as f:
        js = f.read()
    print(f"app.js size: {len(js)} bytes, lines: {len(js.splitlines())}")
    ide_js_funcs = re.findall(r'function\s+([a-zA-Z0-9_]*[iI][dD][eE][a-zA-Z0-9_]*)\s*\(', js)
    print("IDE functions in app.js:", ide_js_funcs)
    
    # Check editor implementation in app.js
    has_monaco = "monaco" in js.lower()
    has_codemirror = "codemirror" in js.lower()
    has_ace = "ace" in js.lower()
    has_xterm = "xterm" in js.lower() or "terminal" in js.lower()
    print(f"Editor libraries mentioned in app.js: monaco={has_monaco}, codemirror={has_codemirror}, ace={has_ace}, xterm={has_xterm}")
    
    # 3. Check workspace service and routes
    with open("app/services/workspace_service.py", "r", encoding="utf-8") as f:
        ws_code = f.read()
    ws_methods = re.findall(r'def\s+([a-zA-Z0-9_]+)\s*\(self', ws_code)
    print("WorkspaceService methods:", ws_methods)
    
    # 4. Check workspace routes
    with open("app/routes/workspace_routes.py", "r", encoding="utf-8") as f:
        ws_routes = f.read()
    endpoints = re.findall(r'@router\.(get|post|put|delete)\(["\']([^"\']+)["\']', ws_routes)
    print("Workspace API endpoints:", endpoints)

if __name__ == "__main__":
    audit()
