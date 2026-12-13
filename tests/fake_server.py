#!/usr/bin/env python3
"""Tiny HTTP backend used by CPU-only lifecycle tests; never loads a model."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

parser = argparse.ArgumentParser()
parser.add_argument('-m', required=True)
parser.add_argument('--port', type=int, required=True)
parser.add_argument('--ctx-size', type=int, required=True)
args, _ = parser.parse_known_args()
busy = 0
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, value):
        content = json.dumps(value).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == '/health':
            self.send_json({'status': 'ok'})
        elif self.path == '/slots':
            self.send_json([{'id': 0, 'n_ctx': args.ctx_size, 'is_processing': busy > 0}])
        else:
            self.send_error(404)

    def do_POST(self):
        global busy
        self.rfile.read(int(self.headers.get('Content-Length', '0')))
        with lock:
            busy += 1
        try:
            if self.path == '/slow':
                time.sleep(.6)
                self.send_json({'finished': True})
            else:
                content = ('data: ' + json.dumps({'choices': [{'delta': {'content': 'OK'}}],
                    'authorization_seen': self.headers.get('authorization') is not None}) + '\n\ndata: [DONE]\n\n').encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)
        finally:
            with lock:
                busy -= 1


ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
