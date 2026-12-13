# Qwen4-35B-A3B-Uncensored-Local-Deploy

Run uncensored Qwen4 on demand on Mac<br />
Keep coding caches, release the model after idle time

[![Python](https://img.shields.io/badge/Python-3.10%2B-2563EB?style=flat&logo=python&logoColor=white)](AGENTS.md)
[![Node](https://img.shields.io/badge/Node-20%2B-2563EB?style=flat&logo=nodedotjs&logoColor=white)](AGENTS.md)
[![macOS](https://img.shields.io/badge/macOS-Apple_Silicon-0891B2?style=flat&logo=apple&logoColor=white)](docs/DEPLOYMENT.md)
[![License](https://img.shields.io/badge/License-MIT-059669?style=flat&logo=opensourceinitiative&logoColor=white)](LICENSE)

[Quickstart](#quickstart) · [Daily commands](#daily-commands) · [Integration and lifecycle](#integration-and-lifecycle) · [Measured performance](#measured-performance) · [Disclaimer](#disclaimer) · [中文](README.md)

These scripts support local coding: run the community **Qwen4-35B-A3B-Uncensored-Q4_K_M**
on Apple Silicon with llama.cpp, and connect relays and coding clients through an authenticated API.

The first inference request loads the model. It keeps caches during continuous work and exits after 60 idle minutes
following the last completed request. Inspect status or stop it yourself to release resources sooner. Deployment is independent of Ollama.

> [!IMPORTANT]
> This project supports lawful coding, learning and research. “Uncensored” does not authorize unlawful use.
> Read the [disclaimer](#disclaimer) before using or deploying it.

| Task | Run llama-server directly | This project |
|---|---|---|
| Load the model | Start the process manually | Wake on the first inference request |
| Coding breaks | Manage process and cache lifetime | Keep the process for 60 idle minutes |
| API integration | Configure server and clients | One authenticated proxy entry point |
| Reproduce installation | Choose files and versions | Pin versions and SHA256 in a manifest |

- Fits: sustained local coding with queued requests.
- Limited: one slot; long-prompt latency and model memory use.

## Quickstart

- Apple Silicon macOS
- Git, Python≥3.10, Node≥20
- curl, ~36GB + spare space

The example was tested on an M3 Pro / 36GiB Mac; adjust and validate on other hardware.
Weights and runtime binaries are not bundled. Let an Agent deploy from scratch or follow the manual steps.

### Deploy with an AI Agent

Copy the entire prompt into a new conversation with a coding Agent that has local terminal access. It will acquire the repository first:

```text
Help me deploy Qwen4-35B-A3B-Uncensored on this machine.
Repository: https://github.com/guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy
Clone into a suitable working directory and enter the project; reuse an existing checkout without overwriting its configuration.
Read README.md, AGENTS.md and docs/DEPLOYMENT.md; check hardware, dependencies, disk, ports and existing model processes.
Run setup; reuse existing weights and runtime, or download and verify with the manifest. Avoid duplicate large-model processes.
Protect .env; never print or upload tokens. Run doctor, then install the project background entry point.
Send the example request and verify status and idle stopping. Report actual results and untested items.
```

### Deploy manually

Clone and initialize the project; skip cloning if you already have a local checkout:

```sh
git clone https://github.com/guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy.git
cd Qwen4-35B-A3B-Uncensored-Local-Deploy
python3 modelctl.py setup
```

This creates ignored `config.json` and `.env` files; the random token is not printed.
If the GGUF and runtime already exist, edit their paths in the config. Absolute paths are supported.

If files are missing, install the pinned runtime and download the model:

```sh
python3 modelctl.py install-runtime
python3 modelctl.py download --workers 8
```

Check configuration, install the background entry point and make the first inference request:

```sh
python3 modelctl.py doctor
python3 modelctl.py service-install
python3 examples/chat.py "Write a Python add function"
```

Expected successful installation output; installing the entry point does not load the model:

```json
{
  "status": "installed",
  "label": "local.qwen4.uncensored",
  "idle_minutes": 60
}
```

> [!IMPORTANT]
> The default entry point is `http://127.0.0.1:8088`. Change `proxy_port` if it is occupied.
> Avoid duplicate large-model processes when migrating. The installer refuses unrelated services with the same label.

For slow downloads, explicitly use an existing local proxy. No private subscriptions or system proxy settings are read or changed:

```sh
python3 modelctl.py download --proxy http://127.0.0.1:7890
```

## Daily commands

Inspect busy/idle state without waking the model or renewing its idle timer:

```sh
python3 modelctl.py status
python3 modelctl.py status --json
```

Use `status` for human-readable output and `status --json` for scripts. Example after setup:

```json
{
  "status": "stopped",
  "idle_minutes": 60,
  "configured_context": 65536
}
```

- `stopped`: the model has not loaded, or has exited.
- `idle_minutes`: unload after 60 minutes without requests.
- `configured_context`: total configured limit, 65536 tokens.

Release resources when finished. Normal stopping refuses a busy model; forcing a stop interrupts active inference:

```sh
python3 modelctl.py stop
```

```sh
python3 modelctl.py stop --force
```

Preload the model, or sample memory for a minute:

```sh
python3 modelctl.py start --wait
python3 modelctl.py memory --seconds 60 --interval 5
```

Save the idle window and reload the background proxy. `idle` alone does not update a running proxy:

```sh
python3 modelctl.py idle 60
python3 modelctl.py service-install
```

Remove the project entry point, then check and stop any remaining model process:

```sh
python3 modelctl.py service-remove
python3 modelctl.py stop
```

## Integration and lifecycle

```mermaid
flowchart LR
    Client["Client or relay"] -->|API request| Proxy["Auth proxy"]
    Proxy -->|Wake and forward| Model["llama-server"]
    CLI["modelctl.py"] -.->|Status and stop| Model
```

- Start the timer after the last request completes.
- New requests reset it; active or queued work prevents exit.
- After 60 idle minutes, unload; the proxy stays to wake it.
- Caches persist until exit; status/list calls do not wake it.

Stopping the model leaves the API entry point enabled; future inference can wake it again.
Choose an **OpenAI-compatible** upstream channel in your relay. The default model ID is `qwen4-35b-uncensored`.
The client API base URL is `http://127.0.0.1:8088/v1`; use the token from local `.env`.
Remote access needs your own authenticated tunnel. Personal domains and tunnel credentials are not bundled.

The proxy offers model listing, Chat Completions, Responses, Messages and token counting.
It accepts Bearer and `x-api-key` authentication; inference capabilities depend on the pinned llama.cpp build.
Ollama-native `/api/tags` and `/api/chat` are not provided; an Ollama channel will return 404.
Full sustained Claude Code, Codex and other harness sessions have not been validated.

## Measured performance

M3 Pro / 36GiB, llama.cpp b12977, Q4_K_M, one slot, thinking off:

| Scenario | First content | Server generation | Validation scope |
|---|---:|---:|---|
| Three short coding tasks | 0.46–0.86 s | ~34 tokens/s | 63/63 synthetic checks |
| 32K config, 24540 input | 86.41 s | 30.06 tokens/s | Two sets of 10/10 |
| 64K config, 49863 input | 165.66 s | 29.49 tokens/s | Two sets of 10/10 |

A repeated 9343-token prefix after two minutes reused 9339 tokens; first content fell from 36.99 s to 4.85 s.
That cache test used the interim 15-minute window. The final setting is 60 minutes; a full hour was not wall-clock tested.

First content means the first nonempty client-visible chunk. Generation speed excludes processing the long input.
64K is a total context budget; only ~50K input was tested. That run peaked at 23.63GiB RSS with ~814MiB swap growth.
Several large apps were closed during testing. Concurrent Agents may behave differently. See [benchmarks](docs/BENCHMARKS.md).

<details>
<summary>Configuration, foreground use and development checks</summary>

Defaults: `context_size=65536`, `parallel=1`, `idle_minutes=60`, `reasoning=off`.
Paths resolve relative to the config file. See [example config](config.example.json) and the pinned [manifest](manifest.json).

For foreground use without a LaunchAgent, run the proxy below. After exiting it, inspect and stop any remaining model:

```sh
python3 modelctl.py proxy
```

CPU tests do not download weights, use the GPU or install background services:

```sh
python3 -m unittest discover -s tests -v
node relay/test_proxy.cjs
node relay/test_idle_lifecycle.cjs
python3 scripts/check_public_tree.py
```

macOS/Linux CI is configured; Linux CPU tests do not validate Linux GPU deployment.
Use the `protocols` and `benchmark` subcommands for real-model checks. Benchmarks do not execute generated code by default.
`--evaluate` executes generated Python; the limited evaluator is not a security sandbox.

</details>

## Documentation and troubleshooting

Detailed guides below are currently in Chinese.

| Goal | Guide |
|---|---|
| Install, migrate and configure auth | [Deployment](docs/DEPLOYMENT.md) |
| Inspect, stop and manage resources | [Operations](docs/OPERATIONS.md) |
| Understand caches and idle exit | [Architecture](docs/ARCHITECTURE.md) |
| Reproduce performance and coding checks | [Benchmarks](docs/BENCHMARKS.md) |
| Contribute or publish on GitHub | [Contributing](CONTRIBUTING.md) · [Publishing](docs/PUBLISHING.md) |

| Problem | Action |
|---|---|
| Model listing returns 404 | Choose OpenAI-compatible upstream; check API paths |
| Slow first response | Check cold loading, long input and cache hits |
| Other apps slow down | Inspect memory; stop when idle or reduce context |

## Disclaimer

This project provides deployment scripts and documentation for third-party community models for lawful coding, learning and research. “Uncensored” describes a community model's name or characteristics; it does not imply regulatory approval or endorsement of unlawful uses by the maintainers.

Do not use this project or related models for conduct that violates applicable law, including fraud, infringement of privacy or intellectual property rights, unauthorized attacks, or generating or distributing legally prohibited content. The maintainers do not support, encourage or assist such uses.

Users must determine and comply with applicable laws in their location and the jurisdictions involved in deployment or service provision, third-party licenses and service terms. They bear the responsibility imposed by law for their inputs, generated content, code execution, distribution and service operation. Operators offering access to others are responsible for access authorization, abuse handling and any content or data obligations imposed by law.

Models may produce incorrect, unsafe or infringing content; users should verify outputs before executing, adopting or distributing them. The project is provided “AS IS” under the [MIT license](LICENSE), without guarantees of model or output accuracy, safety or fitness for a particular purpose. To the maximum extent permitted by applicable law, the authors and contributors disclaim liability for losses arising from use, modification, deployment or distribution of the project or model outputs.

This notice does not modify the MIT license's permissions or grant rights to third-party model weights or components; see [third-party notices](THIRD_PARTY_NOTICES.md). It does not exclude or limit liability that cannot lawfully be excluded or limited, excuse unlawful conduct, or guarantee that any party will avoid legal accountability.

## License

Code and documentation use [MIT](LICENSE). Model weights and llama.cpp retain their upstream terms;
see [third-party notices](THIRD_PARTY_NOTICES.md). For security concerns, see [SECURITY.md](SECURITY.md).
