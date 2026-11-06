import os
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

vault_path = Path("E:/vault/Clanker Brain")
if not vault_path.exists():
    print(f"Vault path does not exist: {vault_path}")
    sys.exit(1)

md_files = list(vault_path.rglob("*.md"))
print(f"Total Markdown files in vault: {len(md_files)}")

# Map title to path (both case-sensitive and case-insensitive)
title_map = {}
for f in md_files:
    title_map[f.stem.lower()] = f
    # also relative path without suffix
    rel_stem = str(f.relative_to(vault_path).with_suffix("")).replace("\\", "/").lower()
    title_map[rel_stem] = f

wikilink_pattern = re.compile(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]")

broken_links = {}
total_links = 0
resolved_links = 0

for f in md_files:
    content = f.read_text(encoding="utf-8", errors="replace")
    for match in wikilink_pattern.finditer(content):
        total_links += 1
        target = match.group(1).strip()
        target_clean = target.replace("\\", "/").strip()
        target_stem = Path(target_clean).name.lower()
        target_full = target_clean.lower()
        if target_stem in title_map or target_full in title_map:
            resolved_links += 1
        else:
            broken_links.setdefault(target, []).append(f.name)

print(f"Total wikilinks: {total_links}")
print(f"Resolved links: {resolved_links} ({resolved_links/total_links*100:.1f}%)" if total_links else "0")
print(f"Unresolved links count: {len(broken_links)}")

print("\nUnresolved target links and files linking to them:")
for target, sources in sorted(broken_links.items(), key=lambda x: len(x[1]), reverse=True):
    print(f"  - [[{target}]]: linked in {', '.join(set(sources))}")
