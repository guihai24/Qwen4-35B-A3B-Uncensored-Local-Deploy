"""Check publishable files for local paths, known token formats and large artifacts."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
result = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--cached', '--others', '--exclude-standard'], capture_output=True, text=True)
if result.returncode == 0:
    names = result.stdout.splitlines()
    tracked = set(subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--cached'], capture_output=True, text=True).stdout.splitlines())
else:
    names = [str(p.relative_to(ROOT)) for p in ROOT.rglob('*') if p.is_file()]
    tracked = set()
excluded = ('.git/', '.local/', 'data/', 'models/', 'runtime/', '__pycache__/')
patterns = [r'/Users/[A-Za-z0-9_.-]+/', r'github_pat_[A-Za-z0-9_]{20,}',
            r'gh[pousr]_[A-Za-z0-9]{20,}', r'hf_[A-Za-z0-9]{20,}', r'sk-[A-Za-z0-9]{20,}']
issues = []
count = 0
for name in sorted(set(names)):
    if name.startswith(excluded) or '/__pycache__/' in name or name.endswith('.pyc'):
        if name in tracked and not name.endswith('/.gitkeep'):
            issues.append(name + ': private/runtime artifact is tracked')
        continue
    if name in ('.env', 'config.json') or name.startswith('.env.') and name != '.env.example':
        issues.append(name + ': private configuration must be ignored')
        continue
    path = ROOT / name
    if path.suffix in ('.plist', '.pem', '.key', '.gguf', '.dylib'):
        issues.append(name + ': credential or binary artifact must not be published')
        continue
    if not path.is_file():
        continue
    if path.stat().st_size > 1024 * 1024:
        issues.append(name + ': unexpectedly large source artifact')
        continue
    text = path.read_text(errors='replace')
    for pattern in patterns:
        if re.search(pattern, text):
            issues.append(name + ': local path or credential-like value found')
            break
    count += 1
if issues:
    print('\n'.join(issues))
    raise SystemExit(1)
print(f'Checked {count} publishable files: no machine-specific home paths, known token formats or large artifacts found.')
