import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import modelctl


class ControlsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='modelkit test ')
        self.base = Path(self.temp.name).resolve()
        self.path = self.base / 'config.json'
        modelctl.setup(self.path)
        raw = json.loads(self.path.read_text())
        binary = modelctl.ROOT / 'tests/fake_server.py'
        binary.chmod(0o755)
        raw.update(model_path='fake.gguf', server_binary=str(binary), context_size=2048,
                   idle_minutes=0, model_id='fake-coding-model', startup_timeout_seconds=60)
        (self.base / 'fake.gguf').write_bytes(b'GGUF' + b'\0' * 32)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            raw['proxy_port'] = listener.getsockname()[1]
        self.path.write_text(json.dumps(raw))
        self.cfg = modelctl.load_config(self.path)

    def tearDown(self):
        try:
            modelctl.stop(self.cfg, force=True)
        finally:
            self.temp.cleanup()

    def test_relative_config_and_secret_setup(self):
        self.assertEqual(self.cfg['model_path'], str(self.base / 'fake.gguf'))
        before = (self.base / '.env').read_text()
        result = modelctl.setup(self.path)
        self.assertEqual((self.base / '.env').read_text(), before)
        self.assertNotIn(before.split('=', 1)[1].strip(), json.dumps(result))
        self.assertEqual((self.base / '.env').stat().st_mode & 0o777, 0o600)
        raw = json.loads(self.path.read_text())
        raw['context_size'] = True
        self.path.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            modelctl.load_config(self.path)

    def test_lifecycle_busy_and_pid_identity(self):
        self.assertEqual(modelctl.status(self.cfg)['status'], 'stopped')
        first = modelctl.start(self.cfg, wait=True)
        self.assertEqual(modelctl.status(self.cfg)['status'], 'idle')
        self.assertEqual(modelctl.start(self.cfg)['pid'], first['pid'])
        with self.assertRaises(ValueError):
            modelctl.start(self.cfg, context=4096)
        wrong = {**first, 'process_started': 'not the same process'}
        self.assertFalse(modelctl.process_alive(wrong))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request():
            with opener.open(urllib.request.Request(first['url'] + '/slow', data=b'{}'), timeout=5) as response:
                return json.load(response)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(request)
            deadline = time.monotonic() + 5
            while not modelctl.local_json(first, '/slots')[0]['is_processing']:
                if time.monotonic() > deadline:
                    self.fail('Fake backend did not become busy')
                time.sleep(.01)
            self.assertEqual(modelctl.stop(self.cfg)['status'], 'busy')
            self.assertTrue(modelctl.process_alive(first))
            self.assertTrue(pending.result()['finished'])
        self.assertEqual(modelctl.stop(self.cfg)['status'], 'stopped')
        self.assertEqual(modelctl.status(self.cfg)['status'], 'stopped')

    def test_service_template_stays_in_this_project(self):
        with patch('modelctl.shutil.which', return_value='/example/node'):
            data = modelctl.service_data(self.cfg)
        self.assertEqual(data['Label'], 'local.qwen4.uncensored')
        self.assertEqual(data['EnvironmentVariables']['MODELKIT_CONFIG'], str(self.path))
        self.assertEqual(data['EnvironmentVariables']['MODELKIT_ROOT'], str(modelctl.ROOT))

    @unittest.skipUnless(shutil.which('node'), 'Node is required for proxy integration')
    def test_portable_proxy_cold_list_and_automatic_stop(self):
        token = 'temporary-portable-proxy-test-token'
        env = {**os.environ, 'MODELKIT_TOKEN': token}
        log = (self.base / 'proxy.log').open('w')
        process = subprocess.Popen([sys.executable, str(modelctl.ROOT / 'modelctl.py'),
            '--config', str(self.path), 'proxy'], env=env, stdout=log, stderr=subprocess.STDOUT)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = f"http://127.0.0.1:{self.cfg['proxy_port']}"
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        try:
            deadline = time.monotonic() + 10
            while True:
                try:
                    with opener.open(urllib.request.Request(base + '/v1/models', headers=headers), timeout=1) as response:
                        listed = json.load(response)
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        self.fail((self.base / 'proxy.log').read_text())
                    time.sleep(.1)
            self.assertEqual(listed['data'][0]['id'], 'fake-coding-model')
            self.assertEqual(modelctl.status(self.cfg)['status'], 'stopped')
            body = json.dumps({'model': 'fake-coding-model', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True}).encode()
            # A cold interpreter launch can exceed 15 seconds on hosted macOS.
            # Give the controller its configured startup budget plus proxy overhead.
            try:
                with opener.open(urllib.request.Request(base + '/v1/chat/completions', data=body, headers=headers),
                                 timeout=self.cfg['startup_timeout_seconds'] + 5) as response:
                    streamed = response.read().decode()
            except OSError as error:
                logs = [(self.base / 'proxy.log').read_text()]
                server_log = Path(self.cfg['data_dir']) / 'server.log'
                if server_log.exists():
                    logs.append(server_log.read_text())
                self.fail(f'Cold proxy request failed: {error}\n' + '\n'.join(logs))
            self.assertIn('[DONE]', streamed)
            self.assertIn('"authorization_seen": false', streamed)
            deadline = time.monotonic() + 10
            while modelctl.status(self.cfg)['status'] != 'stopped':
                if time.monotonic() > deadline:
                    self.fail('Portable proxy did not automatically stop the fake model')
                time.sleep(.1)
        finally:
            process.terminate()
            process.wait(timeout=5)
            log.close()


class ReferenceEvaluatorTest(unittest.TestCase):
    def test_trusted_reference_implementations(self):
        for task, expected in (('dependencies', 40), ('lru', 13), ('token_bucket', 10)):
            with self.subTest(task=task):
                result = subprocess.run([sys.executable, '-I', str(modelctl.ROOT / 'benchmarks/check_candidate.py'),
                    task, str(modelctl.ROOT / 'tests' / ('reference_' + task + '.py'))], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['passed'], expected)


if __name__ == '__main__':
    unittest.main()
