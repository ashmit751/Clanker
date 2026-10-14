import re

html = open("frontend/index.html", encoding="utf-8").read()
start = html.find('id="page-ide"')
end = html.find('id="page-tasks"')
if start != -1 and end != -1:
    ide_section = html[start:end]
    print("IDE Section length:", len(ide_section))
    # Write to a file in scratch so we can view it cleanly
    open("scratch/ide_section.html", "w", encoding="utf-8").write(ide_section)
    print("Saved scratch/ide_section.html")
else:
    print("Could not find start or end")
