const http = require('node:http');
const assert = require('node:assert/strict');

async function listen(server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return `http://127.0.0.1:${server.address().port}`;
}

(async () => {
  let qwenCalls = 0;
  const legacyCalls = [];
  const legacy = http.createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    legacyCalls.push({ path: req.url, method: req.method, body, auth: req.headers.authorization });
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ legacy: true, path: req.url, body }));
  });
  const sse = 'data: {"choices":[{"delta":{"content":"你好"}}]}\n\ndata: [DONE]\n\n';
  const qwen = http.createServer(async (req, res) => {
    qwenCalls++;
    if (req.url === '/health') {
      res.setHeader('Content-Type', 'application/json');
      return res.end('{"status":"ok"}');
    }
    let body = '';
    for await (const chunk of req) body += chunk;
    assert.equal(req.headers.authorization, undefined);
    assert.equal(JSON.parse(body).model, 'qwen4-35b-uncensored');
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'X-Backend': 'qwen4' });
    res.write(sse.slice(0, 21));
    setImmediate(() => res.end(sse.slice(21)));
  });
  let proxy;
  try {
    process.env.OLLAMA_UPSTREAM = await listen(legacy);
    process.env.QWEN4_UPSTREAM = await listen(qwen);
    process.env.OLLAMA_PROXY_TOKEN = 'temporary-test-key';
    process.env.QWEN4_ONLY = '0';
    proxy = require('./ollama-auth-proxy.js').createServer();
    const base = await listen(proxy);
    const headers = { Authorization: 'Bearer temporary-test-key', 'Content-Type': 'application/json' };
    for (const route of ['/v1/models', '/qwen4/v1/models']) {
      assert.equal((await fetch(base + route)).status, 401);
      assert.equal((await fetch(base + route, { headers: { Authorization: 'Bearer wrong' } })).status, 401);
    }
    assert.equal(legacyCalls.length, 0);
    assert.equal(qwenCalls, 0);
    const listed = await (await fetch(base + '/qwen4/v1/models', { headers })).json();
    assert.equal(listed.data[0].id, 'qwen4-35b-uncensored');
    assert.equal(qwenCalls, 0, 'Listing must not load or contact the model');
    for (const route of ['/v1/models', '/api/tags', '/api/chat?test=1']) {
      const options = route.includes('chat') ? { headers, method: 'POST', body: '{"model":"qwen2.5:7b"}' } : { headers };
      const result = await (await fetch(base + route, options)).json();
      assert.equal(result.legacy, true);
      assert.equal(result.path, route);
    }
    assert.equal(legacyCalls.at(-1).body, '{"model":"qwen2.5:7b"}');
    assert.equal(legacyCalls.at(-1).auth, undefined);
    const body = JSON.stringify({ model: 'qwen4-35b-uncensored', messages: [{ role: 'user', content: '你好' }], stream: true });
    for (const route of ['/qwen4/v1/chat/completions', '/qwen4/v1/completions']) {
      const result = await fetch(base + route, { method: 'POST', headers, body });
      assert.equal(result.status, 200);
      assert.equal(result.headers.get('x-backend'), 'qwen4');
      assert.equal(await result.text(), sse);
    }
    assert.equal((await fetch(base + '/qwen4/api/chat', { headers })).status, 404);
    assert.equal((await fetch(base + '/qwen4/v1/chat/completions', { headers })).status, 405);
    process.env.QWEN4_UPSTREAM = 'http://127.0.0.1:1';
    const unavailable = await fetch(base + '/qwen4/v1/chat/completions', { method: 'POST', headers, body });
    assert.equal(unavailable.status, 503);
    const stillLegacy = await (await fetch(base + '/api/tags', { headers })).json();
    assert.equal(stillLegacy.legacy, true);
    console.log('Passed: authentication, cold model listing, legacy forwarding, SSE/Unicode, both OpenAI routes, failure isolation.');
  } finally {
    for (const server of [proxy, qwen, legacy].filter(Boolean)) {
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
