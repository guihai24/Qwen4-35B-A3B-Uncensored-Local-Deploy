# Agent development guide

This project deploys the community Qwen4-35B-A3B-Uncensored model on Apple Silicon using llama.cpp. It is a CLI and authenticated proxy, not a model trainer or an Ollama replacement.

## Entry points

| File | Purpose |
|---|---|
| `modelctl.py` | Configuration, process controls and LaunchAgent lifecycle |
| `relay/ollama-auth-proxy.js` | Authentication, API forwarding and idle timer |
| `scripts/` | Downloads, runtime installation, inspection and memory sampling |
| `examples/chat.py` | Authenticated client example |
| `benchmarks/run.py` | Real-model measurements; evaluation is opt-in |
| `tests/` and `relay/test_*.cjs` | CPU-only checks with synthetic backends |

The production entry point is `modelctl.py`; fake servers and reference implementations are test fixtures.

## Constraints

- Keep Python on the standard library and Node on built-in modules unless a dependency is justified.
- Resolve deployment paths from the config directory; keep examples independent of personal home paths.
- Preserve process identity checks, shared startup/stop locks and refusal to manage unrelated LaunchAgents.
- Status and model listing must not load the model or renew the idle timer.
- Active and queued requests must prevent automatic unloading; the tested profile has one inference slot.
- Never log `.env` tokens or publish private configs, tunnel credentials, weights, binaries or runtime logs.
- Keep Chinese and English READMEs consistent with real flags, defaults and measured limits.

## Verification

For control, authentication or lifecycle changes:

```sh
python3 -m unittest discover -s tests -v
node relay/test_proxy.cjs
node relay/test_idle_lifecycle.cjs
python3 scripts/check_public_tree.py
```

These checks require no real model, GPU or LaunchAgent installation. Run real-model benchmarks only when required by the task and report the hardware and input conditions. Generated-code evaluation is opt-in and is not a security sandbox.

Deployment steps and existing-service migration are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Publication checks are in [docs/PUBLISHING.md](docs/PUBLISHING.md).
