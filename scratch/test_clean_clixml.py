import re

raw_err = """#< CLIXML
<Objs Version="1.1.0.1" xmlns="http://schemas.microsoft.com/powershell/2004/04"><S S="Error">The string is missing the terminator: "._x000D__x000A_</S><S S="Error">    + CategoryInfo          : ParserError: (:) [], ParentContainsErrorRecordException_x000D__x000A_</S><S S="Error">    + FullyQualifiedErrorId : TerminatorExpectedAtEndOfString_x000D__x000A_</S><S S="Error"> _x000D__x000A_</S></Objs>"""

def clean_powershell_stderr(text: str) -> str:
    if not text or "#< CLIXML" not in text:
        return text
    matches = re.findall(r'<S S="[^"]*">([^<]*)</S>', text)
    if matches:
        cleaned = "".join(matches).replace("_x000D__x000A_", "\n").replace("_x000A_", "\n")
        return cleaned.strip()
    return text

cleaned = clean_powershell_stderr(raw_err)
print("CLEANED:\n" + cleaned)
