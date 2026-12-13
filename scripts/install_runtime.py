"""Download the pinned runtime, verify it, and safely install its binary directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modelctl import ROOT, load_config

parser = argparse.ArgumentParser()
parser.add_argument('--archive', type=Path, help='Use an already downloaded archive.')
args = parser.parse_args()
cfg = load_config()
if args.archive is not None and not args.archive.is_file():
    raise SystemExit('The supplied local archive does not exist.')
manifest = json.loads((ROOT / 'manifest.json').read_text())['runtime']
target = Path(cfg['server_binary']).parent
if Path(cfg['server_binary']).exists():
    raise SystemExit('Runtime already exists. Choose another target directory to install a different build.')
data = Path(cfg['data_dir'])
data.mkdir(parents=True, exist_ok=True)
archive = args.archive or data / manifest['asset']
if not archive.exists():
    url = f"https://github.com/{manifest['repository']}/releases/download/{manifest['tag']}/{manifest['asset']}"
    part = Path(str(archive) + '.part')
    req = urllib.request.Request(url, headers={'User-Agent': 'Qwen4-35B-A3B-Uncensored-Local-Deploy/0.1'})
    with urllib.request.urlopen(req, timeout=60) as response, part.open('wb') as output:
        shutil.copyfileobj(response, output, 1024 * 1024)
    os.replace(part, archive)
digest = hashlib.sha256()
with archive.open('rb') as source:
    for block in iter(lambda: source.read(1024 * 1024), b''):
        digest.update(block)
if digest.hexdigest() != manifest['sha256']:
    raise SystemExit('Runtime archive SHA256 differs from the pinned manifest.')
target.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=target.parent) as directory:
    temporary = Path(directory).resolve()
    with tarfile.open(archive) as source:
        for item in source.getmembers():
            dest = (temporary / item.name).resolve()
            if not dest.is_relative_to(temporary) or item.isdev() or item.isfifo():
                raise ValueError('Unsafe archive member.')
            if item.issym() or item.islnk():
                link_base = dest.parent if item.issym() else temporary
                if not (link_base / item.linkname).resolve().is_relative_to(temporary):
                    raise ValueError('Archive link escapes the extraction directory.')
        if hasattr(tarfile, 'data_filter'):
            source.extractall(temporary, filter='data')
        else:
            source.extractall(temporary)
    binaries = list(temporary.rglob('llama-server'))
    if len(binaries) != 1:
        raise ValueError('Expected exactly one llama-server executable.')
    shutil.copytree(binaries[0].parent, target, symlinks=True, dirs_exist_ok=target.exists())
    if not (target / 'LICENSE').exists():
        licenses = list(temporary.rglob('LICENSE'))
        if licenses:
            shutil.copy2(licenses[0], target / 'LICENSE')
print(json.dumps({'status': 'installed', 'binary': cfg['server_binary'], 'sha256': digest.hexdigest()}))
