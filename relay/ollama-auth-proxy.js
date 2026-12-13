// Authenticated Qwen4 entry. QWEN4_ONLY=0 enables the optional legacy split mode.
const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');
const { promisify } = require('node:util');
const execFile = promisify(require('node:child_process').execFile);

const fsSync = require('node:fs');
const ROOT = process.env.MODELKIT_ROOT || process.env.QWEN4_ROOT || path.resolve(__dirname, '..');
const configPath = process.env.MODELKIT_CONFIG || path.join(ROOT, 'config.json');
let profile = {};
try { profile = JSON.parse(fsSync.readFileSync(configPath, 'utf8')); }
catch (error) { if (error.code !== 'ENOENT') throw error; }
const DATA_DIR = path.resolve(path.dirname(configPath), profile.data_dir || 'data');
const MODEL = process.env.MODELKIT_MODEL_ID || profile.model_id || 'qwen4-35b-uncensored';
const token = process.env.MODELKIT_TOKEN || process.env.OLLAMA_PROXY_TOKEN;
const port = Number(process.env.PORT || profile.proxy_port || 8088);
const ollama = new URL(process.env.OLLAMA_UPSTREAM || 'http://127.0.0.1:11434');
const qwen4Only = process.env.QWEN4_ONLY !== '0';
let starting;

function createModelLifecycle({ ensureReady, stopModel, idleMs, retryMs = 1000 }) {
  let active = 0;
  let timer;
  let stopping;
  let closed = false;
  function schedule(delay = idleMs) {
    clearTimeout(timer);
    if (closed || active || !stopModel) return;
    timer = setTimeout(() => {
      if (closed || active) return;
      stopping = Promise.resolve().then(stopModel)
        .catch(error => {
          console.error('Qwen4 idle stop failed:', error.message);
          return false;
        })
        .finally(() => { stopping = undefined; });
      stopping.then(stopped => { if (!stopped) schedule(retryMs); });
    }, delay);
    timer.unref();
  }
  return {
    schedule,
    async acquire() {
      active++;
      clearTimeout(timer);
      let released = false;
      const release = () => {
        if (released) return;
        released = true;
        active--;
        if (!active) schedule();
      };
      try {
        // A new request arriving during shutdown must wait before restarting.
        if (stopping) await stopping;
        return { target: await ensureReady(), release };
      } catch (error) {
        release();
        throw error;
      }
    },
    close() { closed = true; clearTimeout(timer); },
  };
}

async function stopOwnedModel() {
  const result = await execFile(process.env.MODELKIT_PYTHON || process.env.QWEN4_PYTHON || 'python3',
    [path.join(ROOT, 'stop_server.py'), '--if-idle'], { timeout: 30000, maxBuffer: 65536 });
  return JSON.parse(result.stdout).status !== 'busy';
}

function json(res, status, value) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(value));
}

async function backend() {
  if (process.env.QWEN4_UPSTREAM) return new URL(process.env.QWEN4_UPSTREAM);
  const state = JSON.parse(await fs.readFile(path.join(DATA_DIR, 'server-state.json'), 'utf8'));
  const url = new URL(state.url);
  if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1') {
    throw new Error('Invalid local Qwen4 service address');
  }
  return url;
}

async function healthy() {
  try {
    const url = await backend();
    const response = await fetch(new URL('/health', url), { signal: AbortSignal.timeout(2000) });
    if (response.ok && (await response.json()).status === 'ok') return url;
  } catch {}
  return null;
}

async function ready() {
  const url = await healthy();
  if (url) return url;
  if (process.env.QWEN4_UPSTREAM || process.env.QWEN4_AUTO_START === '0') {
    throw new Error('The Qwen4 service is unavailable');
  }
  // Share one startup operation across concurrent requests. Model-list requests
  // do not load the model; the first inference request starts it on demand.
  if (!starting) {
    starting = (async () => {
      await execFile(process.env.MODELKIT_PYTHON || process.env.QWEN4_PYTHON || 'python3',
        [path.join(ROOT, 'start_server.py')], { timeout: 30000, maxBuffer: 65536 });
      const deadline = Date.now() + 180000;
      while (Date.now() < deadline) {
        const current = await healthy();
        if (current) return current;
        await new Promise(resolve => setTimeout(resolve, 500));
      }
      throw new Error('Qwen4 startup timed out');
    })().finally(() => { starting = null; });
  }
  return starting;
}

function forward(req, res, target, requestPath, body) {
  return new Promise(resolve => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      resolve();
    };
    const headers = { ...req.headers, host: target.host };
    delete headers.authorization;
    delete headers['x-api-key'];
    if (body !== undefined) {
      headers['content-length'] = String(body.length);
      delete headers['transfer-encoding'];
    }
    const upstream = http.request({
      hostname: target.hostname, port: target.port, method: req.method,
      path: requestPath, headers,
    }, response => {
      res.writeHead(response.statusCode || 502, response.headers);
      response.pipe(res);
      response.on('error', () => res.destroy());
    });
    upstream.on('error', () => {
      if (!res.headersSent) json(res, 502, { error: 'bad_gateway' });
      else res.destroy();
    });
    res.once('finish', finish);
    res.once('close', () => {
      if (!res.writableEnded) upstream.destroy();
      finish();
    });
    req.on('error', () => upstream.destroy());
    if (body === undefined) req.pipe(upstream);
    else upstream.end(body);
  });
}

async function handle(req, res, lifecycle) {
  if (req.headers.authorization !== `Bearer ${token}` && req.headers['x-api-key'] !== token) {
    json(res, 401, { error: 'unauthorized' });
    return;
  }
  const url = new URL(req.url, 'http://localhost');
  const prefixed = url.pathname.startsWith('/qwen4/');
  if (!qwen4Only && !prefixed) {
    forward(req, res, ollama, req.url);
    return;
  }
  const route = prefixed ? url.pathname.slice('/qwen4'.length) : url.pathname;
  if (req.method === 'GET' && route === '/v1/models') {
    json(res, 200, { object: 'list', data: [
      { id: MODEL, object: 'model', created: 0, owned_by: 'local' },
    ] });
    return;
  }
  const endpoints = new Set([
    '/v1/chat/completions', '/v1/completions', '/v1/responses',
    '/v1/messages', '/v1/messages/count_tokens', '/v1/responses/input_tokens',
  ]);
  if (!endpoints.has(route)) {
    json(res, 404, { error: 'unknown_qwen4_endpoint' });
    return;
  }
  if (req.method !== 'POST') {
    json(res, 405, { error: 'method_not_allowed' });
    return;
  }
  let body;
  if (route === '/v1/responses') {
    try {
      const chunks = [];
      let size = 0;
      for await (const chunk of req) {
        size += chunk.length;
        if (size > 8 * 1024 * 1024) throw new Error('body too large');
        chunks.push(chunk);
      }
      body = Buffer.concat(chunks);
      const payload = JSON.parse(body);
      // This llama.cpp build converts Responses into Chat Completions but
      // leaves named tool_choice unchanged. Its parser expects the nested
      // Chat format, while Responses clients send the standard flat name.
      const choice = payload.tool_choice;
      if (choice?.type === 'function' && typeof choice.name === 'string' && !choice.function) {
        payload.tool_choice = { type: 'function', function: { name: choice.name } };
        body = Buffer.from(JSON.stringify(payload));
      }
    } catch {
      json(res, 400, { error: 'invalid_responses_request' });
      return;
    }
  }
  let lease;
  try {
    if (res.destroyed) return;
    lease = await lifecycle.acquire();
    if (res.destroyed) return;
    await forward(req, res, lease.target, route + url.search, body);
  } catch {
    if (!res.destroyed) json(res, 503, { error: 'qwen4_unavailable',
      message: 'The local Qwen4 service could not start. Check the local server log.' });
  } finally {
    lease?.release();
  }
}

function createServer(options = {}) {
  if (!token) throw new Error('Missing OLLAMA_PROXY_TOKEN');
  const idleMs = options.idleMs ?? Number(process.env.QWEN4_IDLE_MS ?? (Number(profile.idle_minutes ?? 60) * 60000));
  if (!Number.isFinite(idleMs) || idleMs < 0) throw new Error('Invalid QWEN4_IDLE_MS');
  const lifecycle = createModelLifecycle({
    ensureReady: options.ensureReady || ready,
    stopModel: options.stopModel || (!process.env.QWEN4_UPSTREAM && process.env.QWEN4_AUTO_STOP !== '0' ? stopOwnedModel : undefined),
    idleMs,
    retryMs: options.retryMs ?? 1000,
  });
  const server = http.createServer((req, res) => {
    handle(req, res, lifecycle).catch(() => {
      if (!res.headersSent) json(res, 502, { error: 'bad_gateway' });
      else res.destroy();
    });
  });
  server.once('listening', () => lifecycle.schedule());
  server.once('close', () => lifecycle.close());
  return server;
}

if (require.main === module) {
  createServer().listen(port, '127.0.0.1', () => {
    console.log(`Authenticated model proxy listening on 127.0.0.1:${port}`);
    console.log(qwen4Only ? 'Qwen4-only model entry: /v1/*'
      : 'Ollama: /v1/* and /api/*; Qwen4: /qwen4/v1/*');
  });
}

module.exports = { createServer };
