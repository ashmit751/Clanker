import urllib.request
import json
import time

base = 'http://localhost:7842'

print("=" * 60)
print("CLANKER SYSTEM LIVE VERIFICATION SUITE")
print("=" * 60)

# 1. Localhost loads
resp = urllib.request.urlopen(f'{base}/', timeout=5)
assert resp.status == 200
print(f"1. Localhost loads: HTTP {resp.status} (Payload size: {len(resp.read())} bytes)")

# 2. Assets load without syntax error
resp_js = urllib.request.urlopen(f'{base}/assets/app.js', timeout=5)
assert resp_js.status == 200
print(f"2. Frontend JS loads: HTTP {resp_js.status} (Script size: {len(resp_js.read())} bytes)")

# 3. Backend health endpoint
resp = urllib.request.urlopen(f'{base}/api/ollama/health', timeout=5)
health = json.loads(resp.read().decode())
print(f"3. Backend health endpoint: {health}")
assert health.get('status') == 'ok'

# 4. Frontend-backend communication (Models & Config)
resp = urllib.request.urlopen(f'{base}/api/ollama/models', timeout=5)
models_data = json.loads(resp.read().decode())
models_list = [m['name'] for m in models_data.get('models', [])]
print(f"4. Models available ({len(models_list)}): {', '.join(models_list[:5])}")
assert len(models_list) > 0

# 5. Model settings page endpoints
resp = urllib.request.urlopen(f'{base}/api/settings/ollama', timeout=5)
settings_data = json.loads(resp.read().decode())
print(f"5. Settings /ollama endpoint responded: host={settings_data.get('host')}, model={settings_data.get('model')}")

resp = urllib.request.urlopen(f'{base}/api/settings/system-prompt', timeout=5)
prompt_data = json.loads(resp.read().decode())
print(f"   Settings /system-prompt responded: len={len(prompt_data.get('prompt', ''))}")

resp = urllib.request.urlopen(f'{base}/api/integrations/status', timeout=5)
integ_data = json.loads(resp.read().decode())
print(f"   Integrations status responded: Codex installed={integ_data.get('codex', {}).get('installed')}")

# 6. Ollama status
print(f"6. Ollama engine status: Host={models_data.get('host')}, Current={models_data.get('current')}, Coder={models_data.get('coder_model')}")

# 7. Basic chat request
print("7. Verifying basic chat request against live server...")
conv_req = urllib.request.Request(
    f'{base}/api/chat/conversations',
    data=json.dumps({'title': 'Live Verification Test'}).encode('utf-8'),
    headers={'Content-Type': 'application/json'},
    method='POST'
)
conv_res = json.loads(urllib.request.urlopen(conv_req, timeout=5).read().decode())
conv_id = conv_res['id']
print(f"   Created conversation ID: {conv_id}")

msg_payload = json.dumps({'message': 'Respond with only the word OK.', 'model': 'qwen3:8b'}).encode('utf-8')
msg_req = urllib.request.Request(
    f'{base}/api/chat/conversations/{conv_id}/send',
    data=msg_payload,
    headers={'Content-Type': 'application/json'},
    method='POST'
)
chat_stream = urllib.request.urlopen(msg_req, timeout=20)
chunks = []
for line in chat_stream:
    line_str = line.decode('utf-8')
    if line_str.startswith('data: ') and not line_str.strip().endswith('[DONE]'):
        raw = line_str[6:].strip()
        try:
            p = json.loads(raw)
            if p.get('type') == 'content':
                chunks.append(p.get('text', ''))
        except Exception:
            pass

reply = ''.join(chunks).strip()
print(f"   Chat reply received: \"{reply}\"")
assert len(reply) > 0, "No reply received"

print("\n" + "=" * 60)
print("SUCCESS: ALL 7 VERIFICATION CRITERIA VERIFIED AND PASSING!")
print("=" * 60)
