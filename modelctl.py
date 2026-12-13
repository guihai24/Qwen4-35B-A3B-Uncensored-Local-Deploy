#!/usr/bin/env python3
"""Portable, standard-library controls for one local llama.cpp instance."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
_CHILDREN = {}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, path)


def config_path(value=None):
    return Path(value or os.environ.get('MODELKIT_CONFIG') or ROOT / 'config.json').expanduser().resolve()


def load_config(value=None):
    path = config_path(value)
    if not path.exists():
        raise ValueError('Run python3 modelctl.py setup first, then edit config.json.')
    defaults = json.loads((ROOT / 'config.example.json').read_text())
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError('Configuration must be a JSON object.')
    cfg = {**defaults, **raw}
    for name in ('context_size', 'threads', 'threads_batch', 'batch_size', 'ubatch_size',
                 'parallel', 'proxy_port', 'startup_timeout_seconds'):
        if type(cfg[name]) is not int or cfg[name] <= 0:
            raise ValueError(f'{name} must be a positive integer.')
    if cfg['context_size'] < 1024 or cfg['proxy_port'] > 65535:
        raise ValueError('Invalid context size or proxy port.')
    if type(cfg['idle_minutes']) is not int or not 0 <= cfg['idle_minutes'] <= 180:
        raise ValueError('idle_minutes must be an integer between 0 and 180.')
    if cfg['parallel'] != 1:
        raise ValueError('This tested profile supports one inference slot; requests may queue.')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', cfg['service_label']):
        raise ValueError('Invalid service_label.')
    for name in ('model_path', 'server_binary', 'data_dir'):
        item = Path(cfg[name]).expanduser()
        cfg[name] = str((path.parent / item).resolve() if not item.is_absolute() else item.resolve())
    cfg['_path'] = str(path)
    return cfg


def read_env(path):
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            key, sep, value = line.partition('=')
            if not sep or not re.fullmatch(r'[A-Z][A-Z0-9_]*', key.strip()):
                raise ValueError('Invalid .env line; use KEY=value without shell expressions.')
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '\"\'':
                value = value[1:-1]
            values[key.strip()] = value
    return values


def proxy_env(cfg):
    env = {**read_env(Path(cfg['_path']).parent / '.env'), **os.environ}
    token = env.get('MODELKIT_TOKEN') or env.get('OLLAMA_PROXY_TOKEN')
    if not token or token == 'replace-with-a-long-random-secret':
        raise ValueError('Set MODELKIT_TOKEN in .env; setup generates one without printing it.')
    env.update(MODELKIT_TOKEN=token, MODELKIT_ROOT=str(ROOT),
               MODELKIT_CONFIG=cfg['_path'], MODELKIT_PYTHON=sys.executable)
    return env


def setup(value=None):
    path = config_path(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes((ROOT / 'config.example.json').read_bytes())
    cfg = load_config(path)
    for name in ('data_dir',):
        Path(cfg[name]).mkdir(parents=True, exist_ok=True)
    for name in ('model_path', 'server_binary'):
        Path(cfg[name]).parent.mkdir(parents=True, exist_ok=True)
    env = path.parent / '.env'
    if not env.exists():
        fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as target:
            target.write('MODELKIT_TOKEN=' + secrets.token_urlsafe(32) + '\n')
    return {'status': 'ready_to_configure', 'config': str(path), 'secret_file': str(env),
            'next': 'Edit paths, then install-runtime/download or point to existing files.'}


@contextlib.contextmanager
def startup_lock(cfg):
    directory = Path(cfg['data_dir'])
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'server-start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read_state(cfg):
    path = Path(cfg['data_dir']) / 'server-state.json'
    return json.loads(path.read_text()) if path.exists() else None


def process_stamp(pid):
    return subprocess.run(['ps', '-p', str(pid), '-o', 'lstart='], capture_output=True, text=True).stdout.strip()


def process_alive(state):
    if not state:
        return False
    result = subprocess.run(['ps', '-p', str(state['pid']), '-ww', '-o', 'command='], capture_output=True, text=True)
    if result.returncode and result.stderr.strip():
        raise RuntimeError('Cannot inspect model process: ' + result.stderr.strip())
    command = result.stdout.strip()
    return (state['binary'] in command and f"--port {state['port']}" in command
            and state['model_path'] in command
            and process_stamp(state['pid']) == state['process_started'])


def local_json(state, endpoint):
    from urllib.parse import urlparse
    url = urlparse(state['url'])
    if url.scheme != 'http' or url.hostname != '127.0.0.1':
        raise ValueError('Invalid local model state URL.')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(state['url'] + endpoint, timeout=3) as response:
        return json.load(response)


def start(cfg, wait=False, context=None):
    context = context or cfg['context_size']
    if context < 1024:
        raise ValueError('Context must be at least 1024 tokens.')
    with startup_lock(cfg):
        old = read_state(cfg)
        if process_alive(old):
            if old['ctx'] != context:
                raise ValueError('Stop the model before changing its context size.')
            return {'status': 'already_running', **old}
        model, binary = Path(cfg['model_path']), Path(cfg['server_binary'])
        if not model.is_file() or not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError('Model or executable missing; check config.json, download and install-runtime.')
        with model.open('rb') as source:
            if source.read(4) != b'GGUF':
                raise ValueError('Configured model is not a GGUF file.')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        command = [str(binary), '-m', str(model), '--alias', cfg['model_id'], '--host', '127.0.0.1',
                   '--port', str(port), '--ctx-size', str(context), '--parallel', '1',
                   '--gpu-layers', str(cfg['gpu_layers']), '--load-mode', cfg['load_mode'],
                   '--lazy-mode', cfg['lazy_mode'], '--jinja', '--reasoning', cfg['reasoning'],
                   '--threads', str(cfg['threads']), '--threads-batch', str(cfg['threads_batch']),
                   '--batch-size', str(cfg['batch_size']), '--ubatch-size', str(cfg['ubatch_size']),
                   '--cache-ram', '0', '--metrics', '--no-warmup', '--log-verbosity', str(cfg['log_verbosity'])]
        log = Path(cfg['data_dir']) / 'server.log'
        with log.open('w') as output:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                                       cwd=ROOT, start_new_session=True)
        _CHILDREN[process.pid] = process
        state = {'pid': process.pid, 'port': port, 'url': f'http://127.0.0.1:{port}',
                 'model': cfg['model_id'], 'ctx': context, 'binary': str(binary),
                 'model_path': str(model), 'process_started': process_stamp(process.pid),
                 'command': command, 'log': str(log)}
        atomic_json(Path(cfg['data_dir']) / 'server-state.json', state)
        if wait:
            deadline = time.monotonic() + cfg['startup_timeout_seconds']
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError('Model exited while loading; inspect data/server.log.')
                try:
                    if local_json(state, '/health').get('status') == 'ok':
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(.3)
            else:
                raise RuntimeError('Model loading timed out; inspect status before retrying.')
        return {'status': 'started', **state}


def stop(cfg, force=False):
    with startup_lock(cfg):
        state = read_state(cfg)
        if not process_alive(state):
            return {'status': 'already_stopped'}
        if not force and any(slot.get('is_processing') for slot in local_json(state, '/slots')):
            return {'status': 'busy'}
        os.kill(state['pid'], signal.SIGTERM)
        deadline = time.monotonic() + 15
        while process_alive(state):
            if time.monotonic() > deadline:
                raise RuntimeError('Model has not exited; no force-kill was issued.')
            time.sleep(.1)
        child = _CHILDREN.pop(state['pid'], None)
        if child:
            child.wait(timeout=2)
        return {'status': 'stopped', 'pid': state['pid']}


def status(cfg):
    state = read_state(cfg)
    result = {'status': 'stopped', 'idle_minutes': cfg['idle_minutes'],
              'configured_context': cfg['context_size']}
    if not process_alive(state):
        return result
    result.update(pid=state['pid'], url=state['url'], context=state['ctx'])
    metrics = subprocess.run(['ps', '-p', str(state['pid']), '-o', 'rss=,%cpu='], capture_output=True, text=True).stdout.split()
    if len(metrics) == 2:
        result.update(rss_gib=round(int(metrics[0]) / 1024**2, 2), cpu_percent=float(metrics[1]))
    try:
        slots = local_json(state, '/slots')
        result['status'] = 'busy' if any(slot.get('is_processing') for slot in slots) else 'idle'
        result['context'] = slots[0]['n_ctx']
    except urllib.error.HTTPError as error:
        result['status'] = 'loading' if error.code == 503 else 'unreachable'
    except (OSError, ValueError):
        result['status'] = 'unreachable'
    return result


def doctor(cfg):
    checks = {'platform': sys.platform, 'machine': os.uname().machine,
              'model_exists': Path(cfg['model_path']).is_file(),
              'runtime_executable': os.access(cfg['server_binary'], os.X_OK),
              'node': shutil.which('node'), 'python': sys.version.split()[0]}
    if checks['runtime_executable']:
        result = subprocess.run([cfg['server_binary'], '--help'], capture_output=True, text=True, timeout=15)
        text = result.stdout + result.stderr
        checks['lazy_mode_supported'] = '--lazy-mode' in text
        checks['load_mode_supported'] = '--load-mode' in text
    with socket.socket() as listener:
        try:
            listener.bind(('127.0.0.1', cfg['proxy_port']))
            checks['proxy_port_available'] = True
        except OSError:
            checks['proxy_port_available'] = False
    return checks


def service_path(cfg):
    return Path.home() / 'Library/LaunchAgents' / (cfg['service_label'] + '.plist')


def service_data(cfg):
    env = proxy_env(cfg)
    node = shutil.which('node')
    if not node:
        raise ValueError('Node.js 20 or later is required.')
    return {'Label': cfg['service_label'], 'ProgramArguments': [node, str(ROOT / 'relay/ollama-auth-proxy.js')],
            'RunAtLoad': True, 'KeepAlive': True,
            'EnvironmentVariables': {k: env[k] for k in ('MODELKIT_TOKEN', 'MODELKIT_ROOT', 'MODELKIT_CONFIG', 'MODELKIT_PYTHON')},
            'StandardOutPath': str(Path(cfg['data_dir']) / 'proxy.stdout.log'),
            'StandardErrorPath': str(Path(cfg['data_dir']) / 'proxy.stderr.log')}


def install_service(cfg):
    if sys.platform != 'darwin':
        raise ValueError('LaunchAgent installation is supported on macOS only.')
    if status(cfg)['status'] in ('busy', 'loading'):
        raise ValueError('Wait for inference/loading to finish before reloading the proxy.')
    path = service_path(cfg)
    old = path.read_bytes() if path.exists() else None
    if old and plistlib.loads(old).get('EnvironmentVariables', {}).get('MODELKIT_ROOT') != str(ROOT):
        raise ValueError('Existing service belongs to another project; choose a different service_label.')
    if old is None:
        with socket.socket() as listener:
            try:
                listener.bind(('127.0.0.1', cfg['proxy_port']))
            except OSError:
                raise ValueError('Proxy port is already in use; choose another proxy_port before installing.') from None
    domain, label = f'gui/{os.getuid()}', cfg['service_label']
    Path(cfg['data_dir']).mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    def reload(content):
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(content)
        tmp.chmod(0o600)
        os.replace(tmp, path)
        subprocess.run(['launchctl', 'bootout', domain + '/' + label], capture_output=True, text=True)
        deadline = time.monotonic() + 10
        while subprocess.run(['launchctl', 'print', domain + '/' + label], capture_output=True).returncode == 0:
            if time.monotonic() > deadline:
                raise RuntimeError('Old service did not unregister.')
            time.sleep(.2)
        for _ in range(8):
            time.sleep(.3)
            subprocess.run(['launchctl', 'bootstrap', domain, str(path)], capture_output=True, text=True)
            if subprocess.run(['launchctl', 'print', domain + '/' + label], capture_output=True).returncode == 0:
                break
        else:
            raise RuntimeError('Could not register LaunchAgent.')
        deadline = time.monotonic() + 20
        env = proxy_env(cfg)
        req = urllib.request.Request(f"http://127.0.0.1:{cfg['proxy_port']}/v1/models", headers={'Authorization': 'Bearer ' + env['MODELKIT_TOKEN']})
        while time.monotonic() < deadline:
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=2) as response:
                    if json.load(response)['data'][0]['id'] == cfg['model_id']:
                        return
            except (OSError, ValueError):
                pass
            time.sleep(.2)
        raise RuntimeError('Proxy HTTP endpoint did not become ready.')
    if old:
        backup = Path(cfg['data_dir']) / 'launchagent.backup.plist'
        backup.write_bytes(old)
        backup.chmod(0o600)
    try:
        reload(plistlib.dumps(service_data(cfg)))
    except Exception:
        subprocess.run(['launchctl', 'bootout', domain + '/' + label], capture_output=True)
        if old:
            reload(old)
        else:
            path.unlink(missing_ok=True)
        raise
    return {'status': 'installed', 'label': label, 'idle_minutes': cfg['idle_minutes']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config')
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('setup', 'status', 'doctor', 'proxy', 'service-install', 'service-remove'):
        item = sub.add_parser(name)
        if name == 'status':
            item.add_argument('--json', action='store_true')
    item = sub.add_parser('start')
    item.add_argument('--wait', action='store_true')
    item.add_argument('--ctx', type=int)
    item = sub.add_parser('stop')
    item.add_argument('--force', action='store_true')
    item = sub.add_parser('idle')
    item.add_argument('minutes', type=int)
    for name in ('download', 'install-runtime', 'inspect', 'benchmark', 'protocols', 'memory'):
        item = sub.add_parser(name)
        item.add_argument('extra', nargs=argparse.REMAINDER)
    arguments = list(sys.argv[1:] if argv is None else argv)
    args, unknown = parser.parse_known_args(arguments)
    delegated = ('download', 'install-runtime', 'inspect', 'benchmark', 'protocols', 'memory')
    if unknown and args.action not in delegated:
        parser.error('unrecognized arguments: ' + ' '.join(unknown))
    if args.action == 'setup':
        result = setup(args.config)
    else:
        cfg = load_config(args.config)
        if args.action == 'start':
            result = start(cfg, args.wait, args.ctx)
        elif args.action == 'stop':
            result = stop(cfg, args.force)
        elif args.action == 'status':
            result = status(cfg)
            if not args.json:
                labels = {'stopped': '已停止', 'idle': '空闲，模型已加载并保留缓存', 'busy': '忙碌，正在处理请求', 'loading': '正在加载', 'unreachable': '进程运行但状态暂不可读'}
                print('状态：' + labels[result['status']])
                print(f"自动退出：最后一轮结束后空闲 {result['idle_minutes']} 分钟")
                if 'pid' in result:
                    print(f"PID：{result['pid']}；上下文：{result['context']} tokens")
                    print(f"CPU：{result.get('cpu_percent', '?')}%；RSS：{result.get('rss_gib', '?')} GiB（含映射文件页）")
                print('查看状态不会加载模型或重置计时。')
                return
        elif args.action == 'doctor':
            result = doctor(cfg)
        elif args.action == 'proxy':
            env = proxy_env(cfg)
            node = shutil.which('node')
            if not node:
                raise ValueError('Install Node.js 20 or later.')
            os.execvpe(node, [node, str(ROOT / 'relay/ollama-auth-proxy.js')], env)
        elif args.action == 'service-install':
            result = install_service(cfg)
        elif args.action == 'service-remove':
            path = service_path(cfg)
            if path.exists():
                if plistlib.loads(path.read_bytes()).get('EnvironmentVariables', {}).get('MODELKIT_ROOT') != str(ROOT):
                    raise ValueError('Refusing to remove another project service.')
                subprocess.run(['launchctl', 'bootout', f"gui/{os.getuid()}/{cfg['service_label']}"], capture_output=True)
                path.unlink()
            result = {'status': 'service_removed', 'note': 'Use stop to release any remaining model process.'}
        elif args.action == 'idle':
            raw = json.loads(Path(cfg['_path']).read_text())
            raw['idle_minutes'] = args.minutes
            if not 0 <= args.minutes <= 180:
                raise ValueError('Idle minutes must be between 0 and 180.')
            atomic_json(Path(cfg['_path']), raw)
            result = {'status': 'saved', 'idle_minutes': args.minutes,
                      'next': 'Run service-install to reload an installed service, or restart the foreground proxy.'}
        else:
            names = {'download': 'scripts/download_model.py', 'install-runtime': 'scripts/install_runtime.py',
                     'inspect': 'scripts/inspect_gguf.py', 'benchmark': 'benchmarks/run.py',
                     'protocols': 'relay/verify_protocols.py', 'memory': 'scripts/memory_monitor.py'}
            env = {**os.environ, 'MODELKIT_CONFIG': cfg['_path']}
            index = next(i for i, value in enumerate(arguments) if value == args.action and (i == 0 or arguments[i - 1] != '--config'))
            raise SystemExit(subprocess.call([sys.executable, str(ROOT / names[args.action]), *arguments[index + 1:]], env=env))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        raise SystemExit(str(error))
