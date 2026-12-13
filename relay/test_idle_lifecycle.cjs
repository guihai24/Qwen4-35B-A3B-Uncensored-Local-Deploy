const http = require('node:http');
const assert = require('node:assert/strict');
process.env.OLLAMA_PROXY_TOKEN = 'temporary-idle-test-key';
const { createServer } = require('./ollama-auth-proxy.js');
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; };
async function until(predicate) {
  const deadline = Date.now() + 5000;
  while (!predicate()) {
    if (Date.now() > deadline) throw new Error('Timed out waiting for lifecycle state');
    await pause(10);
  }
}
async function listen(server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return new URL(`http://127.0.0.1:${server.address().port}`);
}

(async () => {
  let loaded = false, loads = 0, stops = 0, activeBackend = 0;
  let stoppingGate, startupGate;
  const responses = new Map();
  const upstream = http.createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    const label = JSON.parse(body).label;
    activeBackend++;
    let finished = false;
    const finish = () => { if (!finished) { finished = true; activeBackend--; } };
    res.on('finish', finish);
    res.on('close', finish);
    responses.set(label, res);
    res.writeHead(200, { 'Content-Type': 'text/event-stream' });
    res.write('data: {"choices":[{"delta":{"content":"hello"}}]}\n\n');
  });
  let proxy;
  try {
    const backend = await listen(upstream);
    const options = { idleMs: 0, retryMs: 10,
      ensureReady: async () => {
        if (!loaded) { loads++; loaded = true; }
        if (startupGate) await startupGate.promise;
        return backend;
      },
      stopModel: async () => {
        if (activeBackend) return false;
        if (stoppingGate) await stoppingGate.promise;
        if (loaded) { stops++; loaded = false; }
        return true;
      },
    };
    proxy = createServer(options);
    let base = await listen(proxy);
    let canceledStartupClosed = false;
    proxy.on('request', (req, res) => {
      if (req.headers['x-test-label'] === 'canceled-start') res.once('close', () => { canceledStartupClosed = true; });
    });
    const headers = { Authorization: 'Bearer temporary-idle-test-key', 'Content-Type': 'application/json' };
    const chat = (label, signal) => fetch(new URL('/v1/chat/completions', base), {
      method: 'POST', headers: { ...headers, 'X-Test-Label': label }, signal, body: JSON.stringify({ model: 'qwen4-35b-uncensored', label }),
    });
    await pause(20);
    assert.equal((await fetch(new URL('/v1/models', base), { headers })).status, 200);
    assert.equal(loads, 0, 'Listing must keep a cold model unloaded');

    const a = await chat('a');
    const aText = a.text();
    const b = await chat('b');
    const bText = b.text();
    responses.get('b').end('data: [DONE]\n\n');
    assert.match(await bText, /DONE/);
    await pause(40);
    assert.equal(stops, 0, 'Finishing one request must not stop another stream');
    assert.equal(loaded, true);
    stoppingGate = deferred();
    responses.get('a').end('data: [DONE]\n\n');
    assert.match(await aText, /DONE/);
    await pause(40);
    const cPromise = chat('c');
    await pause(40);
    assert.equal(responses.has('c'), false, 'A request must wait for shutdown to finish');
    stoppingGate.resolve(); stoppingGate = undefined;
    const c = await cPromise;
    assert.equal(loads, 2, 'The request arriving during shutdown must restart the model');
    const cText = c.text();
    responses.get('c').end('data: [DONE]\n\n');
    await cText;
    await until(() => !loaded);

    startupGate = deferred();
    const controller = new AbortController();
    const canceled = chat('canceled-start', controller.signal).catch(error => error);
    await until(() => loaded);
    controller.abort();
    await canceled;
    await until(() => canceledStartupClosed);
    startupGate.resolve(); startupGate = undefined;
    await until(() => !loaded);
    assert.equal(responses.has('canceled-start'), false, 'An aborted startup must not forward a request');

    const streamController = new AbortController();
    const stream = await chat('canceled-stream', streamController.signal);
    const streamText = stream.text().catch(error => error);
    streamController.abort();
    await streamText;
    await until(() => !loaded && activeBackend === 0);
    assert.equal((await fetch(new URL('/v1/models', base), { headers })).status, 200);
    assert.equal(loaded, false, 'Listing after shutdown must not reload the model');
    proxy.closeAllConnections();
    await new Promise(resolve => proxy.close(resolve));
    proxy = createServer({ ...options, idleMs: 300 });
    base = await listen(proxy);
    const firstWarm = await chat('warm-first');
    const firstWarmText = firstWarm.text();
    responses.get('warm-first').end('data: [DONE]\n\n');
    await firstWarmText;
    const loadsBeforeGap = loads;
    await pause(180);
    assert.equal(loaded, true, 'A thinking/tool gap must keep the model loaded');
    const nextWarm = await chat('warm-next');
    const nextWarmText = nextWarm.text();
    responses.get('warm-next').end('data: [DONE]\n\n');
    await nextWarmText;
    assert.equal(loads, loadsBeforeGap, 'The next turn must reuse the loaded model');
    await pause(180);
    assert.equal(loaded, true, 'A new request must restart the idle countdown');
    await until(() => !loaded);
    console.log('Passed: cold listings, overlapping streams, shutdown/start race, aborted startup, canceled stream, delayed unload and countdown reset across turns.');
  } finally {
    stoppingGate?.resolve(); startupGate?.resolve();
    for (const server of [proxy, upstream].filter(Boolean)) {
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
