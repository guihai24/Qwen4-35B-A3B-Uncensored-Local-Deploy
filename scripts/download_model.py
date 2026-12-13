import concurrent.futures
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
import urllib.request
import re

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import load_config
ROOT = Path(__file__).resolve().parent.parent
cfg = load_config()
manifest = json.loads((ROOT/'manifest.json').read_text())['model']
DEST = Path(cfg['model_path'])
DEST.parent.mkdir(parents=True, exist_ok=True)
PART = Path(str(DEST) + '.part')
DATA = Path(cfg['data_dir'])
DATA.mkdir(parents=True, exist_ok=True)
STATE = DATA/'download-state.json'
SIZE = manifest['bytes']
SHA256 = manifest['sha256']
URL = ('https://huggingface.co/' + manifest['repository'] + '/resolve/' +
       manifest['revision'] + '/' + manifest['filename'])
CHUNK = 64 * 1024 * 1024
parser = argparse.ArgumentParser()
parser.add_argument('--proxy')
parser.add_argument('--workers', type=int, default=8)
args = parser.parse_args()
WORKERS = args.workers
CHUNKS = DATA / 'download-chunks'
CHUNKS.mkdir(parents=True, exist_ok=True)
if not 1 <= WORKERS <= 16:
    raise ValueError('workers must be between 1 and 16')
lock = threading.Lock()
stop = threading.Event()
signal.signal(signal.SIGINT, lambda *_: stop.set())
signal.signal(signal.SIGTERM, lambda *_: stop.set())

if DEST.exists():
    if DEST.stat().st_size != SIZE:
        raise RuntimeError('Existing model size differs from the pinned manifest.')
    digest = hashlib.sha256()
    with DEST.open('rb') as source:
        for block in iter(lambda: source.read(8*1024*1024), b''):
            digest.update(block)
    if digest.hexdigest() != SHA256:
        raise RuntimeError('Existing model checksum differs from the pinned manifest.')
    print(json.dumps({'status':'already_verified','bytes':SIZE,'sha256':SHA256}),flush=True)
    raise SystemExit(0)
if STATE.exists() and PART.exists():
    state = json.loads(STATE.read_text())
    if state['size'] != SIZE or state['sha256'] != SHA256:
        raise RuntimeError('Resume metadata does not match the pinned model.')
else:
    prefix = PART.stat().st_size if PART.exists() else 0
    if prefix > SIZE:
        raise RuntimeError('Unexpected existing partial file size.')
    state = {'size': SIZE, 'sha256': SHA256, 'prefix': prefix,
             'chunk_size': CHUNK, 'done': list(range(prefix // CHUNK))}
done = set(state['done'])
prefix = state['prefix']
progress = {}
fd = os.open(PART, os.O_CREAT | os.O_RDWR, 0o600)
os.ftruncate(fd, SIZE)

def save():
    state['done'] = sorted(done)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state))
    os.replace(tmp, STATE)

with lock:
    save()

def job(index):
    start = max(index * CHUNK, prefix)
    end = min(SIZE, (index + 1) * CHUNK) - 1
    if start > end:
        with lock:
            done.add(index)
            save()
        return
    chunk_file = CHUNKS / f'{index}.part'
    header_file = CHUNKS / f'{index}.headers'
    received = 0
    # Old partial ranges are reusable only when their HTTP headers match.
    if chunk_file.exists() and header_file.exists():
        ranges = re.findall(r'(?im)^content-range:\s*(.+?)\s*$', header_file.read_text())
        if ranges and ranges[-1] == f'bytes {start}-{end}/{SIZE}':
            received = min(chunk_file.stat().st_size,end+1-start)
    if not received:
        chunk_file.write_bytes(b'')
    failures = 0
    while received < end+1-start:
        if stop.is_set():
            return
        segment_start = start+received
        segment = CHUNKS/f'{index}.segment'
        command = ['/usr/bin/curl', '--http1.1', '-fsSL',
                   '--connect-timeout','20','--max-time','180',
                   '--range',f'{segment_start}-{end}',
                   '-D',str(header_file),'-o',str(segment),URL]
        if args.proxy:
            command[1:1] = ['--proxy',args.proxy]
        process = subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        while process.poll() is None:
            if stop.wait(0.25):
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                break
            if segment.exists():
                with lock:
                    progress[index] = received+min(segment.stat().st_size,end+1-segment_start)
        ranges = re.findall(r'(?im)^content-range:\s*(.+?)\s*$', header_file.read_text()) if header_file.exists() else []
        amount = segment.stat().st_size if segment.exists() else 0
        if ranges and ranges[-1] == f'bytes {segment_start}-{end}/{SIZE}' and 0 < amount <= end+1-segment_start:
            with chunk_file.open('ab') as target, segment.open('rb') as source:
                for data in iter(lambda:source.read(8*1024*1024),b''):
                    target.write(data)
            received += amount
            # Preserve the original full range for safe resume on the next run.
            header_file.write_text(f'content-range: bytes {start}-{end}/{SIZE}\n')
            failures = 0
        else:
            failures += 1
            print(json.dumps({'retry_chunk':index,'attempt':failures,'curl_exit':process.returncode}),flush=True)
            if failures >= 8 and not stop.is_set():
                stop.set()
                raise RuntimeError('Repeated download failures; partial model remains resumable.')
            stop.wait(min(15,2**failures))
        segment.unlink(missing_ok=True)
    position = start
    with chunk_file.open('rb') as source:
        for data in iter(lambda:source.read(8*1024*1024),b''):
            view = memoryview(data)
            while view:
                written = os.pwrite(fd,view,position)
                position += written
                view = view[written:]
    with lock:
        done.add(index)
        save()
    chunk_file.unlink()
    header_file.unlink()

def completed_bytes():
    total = prefix
    for index in done:
        total += max(0, min(SIZE, (index + 1) * CHUNK) - max(prefix, index * CHUNK))
    for index, amount in progress.items():
        if index not in done:
            total += amount
    return total

started = time.monotonic()
last_time, last_bytes = started, completed_bytes()
with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
    pending = {pool.submit(job, i) for i in range(math.ceil(SIZE / CHUNK)) if i not in done}
    while pending:
        finished, pending = concurrent.futures.wait(pending, timeout=10,
                                                   return_when=concurrent.futures.FIRST_EXCEPTION)
        for future in finished:
            future.result()
        now = time.monotonic()
        count = completed_bytes()
        speed = (count - last_bytes) / max(0.01, now - last_time)
        snapshot = {'status': 'downloading', 'GB': round(count / 1e9, 3),
                          'percent': round(count * 100 / SIZE, 2),
                          'MB_per_second': round(speed / 1e6, 2),
                          'remaining_minutes': round((SIZE - count) / speed / 60, 1)
                          if speed > 0 else None}
        (DATA/'download-progress.json').write_text(json.dumps(snapshot))
        print(json.dumps(snapshot),flush=True)
        last_time, last_bytes = now, count
        if stop.is_set():
            for future in pending:
                future.cancel()
            break
os.fsync(fd)
os.close(fd)
if stop.is_set() or len(done) != math.ceil(SIZE / CHUNK):
    print(json.dumps({'status': 'paused', 'completed_chunks': len(done)}), flush=True)
    raise SystemExit(130)
print(json.dumps({'status': 'verifying_sha256'}), flush=True)
digest = hashlib.sha256()
with PART.open('rb') as source:
    for block in iter(lambda: source.read(8 * 1024 * 1024), b''):
        digest.update(block)
if digest.hexdigest() != SHA256:
    raise RuntimeError('Downloaded model checksum does not match its published SHA-256.')
os.replace(PART, DEST)
print(json.dumps({'status': 'complete', 'bytes': SIZE, 'sha256': SHA256,
                  'elapsed_seconds': round(time.monotonic() - started, 1)}), flush=True)
