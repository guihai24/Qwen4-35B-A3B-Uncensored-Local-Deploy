"""Measure coding latency, long-context prefill and cache reuse through the proxy."""
import argparse
import json
from pathlib import Path
import random
import re
import string
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import ROOT, load_config, local_json, proxy_env, read_state

TASKS = {
    'dependencies': 'Implement resolve_order(dependencies), where dependencies maps node names to lists of prerequisites. Include nodes mentioned only as prerequisites. Return a topological ordering, choosing the lexicographically smallest available node at every step. Duplicate edges must not affect the result. Raise ValueError on a cycle, including self-cycles. Do not modify input.',
    'lru': 'Implement class LRUCache(capacity, ttl, clock). capacity is a positive integer; ttl is nonnegative seconds or None for no expiry. clock is a supplied callable returning seconds. Methods: put(key, value), get(key). get returns None on a miss, removes expired entries and updates LRU order on a hit. put refreshes TTL and LRU order. Remove all expired entries before capacity eviction, then evict the least recently used live entry if needed. Expiry is at now >= insertion_time + ttl; get must not extend TTL. Raise ValueError on capacity <= 0 or ttl < 0. A zero TTL expires immediately. Keep falsy values correctly. Use builtins only.',
    'token_bucket': 'Implement class TokenBucket(capacity, rate, clock). Start full. Capacity > 0, rate >= 0, otherwise raise ValueError. allow(amount=1) refills fractional tokens using elapsed seconds up to capacity, consumes amount only if enough, and returns True or False. Negative amount raises ValueError; zero is permitted. If the clock moves backward, do not refill and do not move the last-update timestamp backward.'
}
SYSTEM = 'You are a precise Python engineer. Use builtins only, no imports. Return only the requested complete implementation.'
parser = argparse.ArgumentParser()
parser.add_argument('--url', help='Proxy base URL, without /v1.')
parser.add_argument('--context-tokens', type=int, default=8000)
parser.add_argument('--repeat-gap', type=int, help='Repeat the long request after this many seconds.')
parser.add_argument('--evaluate', action='store_true', help='Execute generated Python in the limited evaluator; opt in explicitly.')
parser.add_argument('--no-cache', action='store_true')
parser.add_argument('--long-only', action='store_true')
args = parser.parse_args()
cfg = load_config()
if args.context_tokens < 1024 or args.context_tokens + 1024 > cfg['context_size']:
    raise SystemExit('Reserve at least 1024 tokens for chat framing and output.')
if args.repeat_gap is not None and not 0 <= args.repeat_gap <= 3600:
    raise SystemExit('repeat-gap must be between 0 and 3600 seconds.')
output = Path(cfg['data_dir']) / 'benchmarks'
output.mkdir(parents=True, exist_ok=True)
base = (args.url or f"http://127.0.0.1:{cfg['proxy_port']}").rstrip('/')
token = proxy_env(cfg)['MODELKIT_TOKEN']
records = []


def chat(prompt, label, max_tokens=600):
    body = {'model': cfg['model_id'], 'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt}],
            'stream': True, 'stream_options': {'include_usage': True}, 'temperature': .2, 'seed': 2026,
            'max_tokens': max_tokens, 'cache_prompt': not args.no_cache}
    req = urllib.request.Request(base + '/v1/chat/completions', data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token,
                 'User-Agent': 'Qwen4-35B-A3B-Uncensored-Local-Deploy/0.1'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if base.startswith('http://127.0.0.1:') else urllib.request.build_opener()
    started = time.monotonic()
    first = None
    text = ''
    usage = {}
    timings = {}
    done = False
    events = []
    with opener.open(req, timeout=600) as response:
        status = response.status
        for raw in response:
            line = raw.decode().strip()
            if not line.startswith('data: '):
                continue
            if line[6:] == '[DONE]':
                done = True
                break
            event = json.loads(line[6:])
            events.append(event)
            usage = event.get('usage') or usage
            timings = event.get('timings') or timings
            for choice in event.get('choices', []):
                content = choice.get('delta', {}).get('content') or ''
                if content and first is None:
                    first = time.monotonic() - started
                text += content
    if not done:
        raise RuntimeError('Stream ended without [DONE].')
    (output / (label + '.response.txt')).write_text(text)
    (output / (label + '.events.json')).write_text(json.dumps(events, ensure_ascii=False))
    result = {'label': label, 'http_status': status, 'wall_seconds': round(time.monotonic() - started, 2),
              'first_content_seconds': round(first, 2) if first is not None else None, 'usage': usage, 'timings': timings}
    if args.evaluate and label != 'warmup':
        task = label if label in TASKS else 'token_bucket'
        fences = re.findall(r'```(?:python|py)?\s*\n(.*?)```', text, re.S)
        code = max(fences, key=len) if fences else text.strip()
        candidate = output / (label + '.py')
        candidate.write_text(code)
        try:
            evaluated = subprocess.run([sys.executable, '-I', str(ROOT / 'benchmarks/check_candidate.py'), task, str(candidate)],
                                       capture_output=True, text=True, timeout=8)
            result['correctness'] = json.loads(evaluated.stdout) if evaluated.returncode == 0 else {'error': evaluated.stderr[-1000:]}
        except subprocess.TimeoutExpired:
            result['correctness'] = {'error': 'Evaluation timed out.'}
    records.append(result)
    (output / 'results.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


def build_context(target):
    state = read_state(cfg)
    rng = random.Random(76184)
    files = []
    for i in range(1200):
        names = [''.join(rng.choices(string.ascii_lowercase + string.digits, k=18)) for _ in range(6)]
        files.append(f'# file: service_{i:04d}.py\nclass Service{i}:\n    names = {names!r}\n    def fetch(self, key): return self.store.get(key)\n')
    bug = ('# file: token_bucket.py\nclass TokenBucket:\n'
           '    def __init__(self, capacity, rate, clock):\n'
           '        self.capacity, self.rate, self.clock = capacity, rate, clock\n'
           '        self.tokens, self.last = capacity, clock()\n'
           '    def allow(self, amount=1):\n'
           '        now = self.clock()\n'
           '        self.tokens += (now-self.last)*self.rate\n'
           '        self.last = now\n'
           '        if self.tokens >= amount:\n'
           '            self.tokens -= amount\n'
           '            return True\n'
           '        return False\n')
    def make(count):
        middle = count // 2
        return ('Specification at the beginning:\n' + TASKS['token_bucket'] + '\n\n' +
                '\n'.join(files[:middle]) + bug + '\n'.join(files[middle:count]) +
                '\nFix token_bucket.py using the specification at the beginning. Return only the complete class.')
    lo, hi = 0, len(files)
    best = make(0)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while lo <= hi:
        middle = (lo + hi) // 2
        value = make(middle)
        req = urllib.request.Request(state['url'] + '/tokenize', data=json.dumps({'content': SYSTEM + '\n' + value, 'add_special': False}).encode(), headers={'Content-Type': 'application/json'})
        with opener.open(req, timeout=15) as response:
            count = len(json.load(response)['tokens'])
        if count <= target:
            best, lo = value, middle + 1
        else:
            hi = middle - 1
    (output / 'long.prompt.txt').write_text(best)
    return best


chat('Reply exactly READY.', 'warmup', 16)
if not args.long_only:
    for task, prompt in TASKS.items():
        chat(prompt, task, 1400)
long_prompt = build_context(args.context_tokens)
chat(long_prompt, 'long')
if args.repeat_gap is not None:
    pid = read_state(cfg)['pid']
    until = time.monotonic() + args.repeat_gap
    while time.monotonic() < until:
        seconds = min(30, until - time.monotonic())
        if seconds > 0:
            time.sleep(seconds)
        print(json.dumps({'stage': 'coding_gap', 'remaining_seconds': max(0, round(until - time.monotonic()))}), flush=True)
    chat(long_prompt, 'long_repeat')
    print(json.dumps({'same_model_pid': read_state(cfg)['pid'] == pid}), flush=True)
print('Results are in data/benchmarks (or the configured data_dir).', flush=True)
