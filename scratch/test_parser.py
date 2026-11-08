import json
import re

def parse_tool_call_flexible(text: str):
    """
    Robustly extract name and arguments from a tool call string,
    even if the model had slight JSON escaping issues in shell command strings.
    """
    text = text.strip()
    # Strip markdown if present
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    # 1. Direct json.loads
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "name" in data:
            return data.get("name"), data.get("arguments", {})
    except Exception as e:
        pass

    # 2. Regex fallback for name and cmd/arguments
    name_m = re.search(r'"name"\s*:\s*"([^"]+)"', text)
    if not name_m:
        return None, None
    name = name_m.group(1)

    # Try extracting arguments object
    args_m = re.search(r'"arguments"\s*:\s*(\{.*\})', text, re.DOTALL)
    if args_m:
        raw_args = args_m.group(1)
        try:
            args = json.loads(raw_args)
            return name, args
        except Exception:
            # Fallback for cmd: "..."
            cmd_m = re.search(r'"cmd"\s*:\s*"((?:\\.|[^"\\])*)"', raw_args)
            if cmd_m:
                return name, {"cmd": cmd_m.group(1).encode().decode('unicode_escape')}
            # Or if cmd runs until end of arguments
            cmd_m2 = re.search(r'"cmd"\s*:\s*"(.*)"\s*\}?$', raw_args, re.DOTALL)
            if cmd_m2:
                cmd_val = cmd_m2.group(1).rstrip('"} \n\r')
                return name, {"cmd": cmd_val}
            return name, {"raw": raw_args}

    return None, None

sample = '{"name": "exec_command", "arguments": {"cmd": "powershell -Command \\"Set-Location -Path \\\\"C:\\\\Users\\\\win10\\\\Documents\\\\GitHub\\\\clanker-agent-sandbox\\\\"\\""}}'
name, args = parse_tool_call_flexible(sample)
print("Parsed name:", name)
print("Parsed args:", args)

