"""Small authenticated Chat Completions example; never prints the key."""
import json
from pathlib import Path
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import load_config, proxy_env

cfg = load_config()
env = proxy_env(cfg)
body = {'model': cfg['model_id'], 'messages': [{'role': 'user', 'content': ' '.join(sys.argv[1:]) or 'Write a Python add function.'}],
        'stream': False, 'temperature': .2, 'max_tokens': 512}
req = urllib.request.Request(f"http://127.0.0.1:{cfg['proxy_port']}/v1/chat/completions", data=json.dumps(body).encode(),
    headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + env['MODELKIT_TOKEN']})
with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=600) as response:
    value = json.load(response)
print(value['choices'][0]['message']['content'])
