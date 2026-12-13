"""Sample process RSS and macOS-wide memory metrics without starting a model."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import load_config, status

parser = argparse.ArgumentParser()
parser.add_argument('--seconds', type=int, default=0)
parser.add_argument('--interval', type=int, default=5)
args = parser.parse_args()
if args.seconds < 0 or args.interval < 1:
    raise SystemExit('Use seconds >= 0 and interval >= 1.')
cfg = load_config()
output = Path(cfg['data_dir']) / 'memory-samples.jsonl'
output.parent.mkdir(parents=True, exist_ok=True)


def run(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        return result.stdout if result.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


until = time.monotonic() + args.seconds
with output.open('a') as target:
    while True:
        model = status(cfg)
        swap = run(['sysctl', 'vm.swapusage']) if sys.platform == 'darwin' else ''
        pressure = run(['memory_pressure', '-Q']) if sys.platform == 'darwin' else ''
        used = re.search(r'used = ([\d.]+)M', swap)
        available = re.search(r'free percentage: (\d+)%', pressure)
        sample = {'time': time.time(), 'model': model,
                  'swap_mib': float(used.group(1)) if used else None,
                  'system_available_percent': int(available.group(1)) if available else None}
        target.write(json.dumps(sample, ensure_ascii=False) + '\n')
        target.flush()
        print(json.dumps(sample, ensure_ascii=False), flush=True)
        if time.monotonic() >= until:
            break
        time.sleep(min(args.interval, max(0, until - time.monotonic())))
