# Security

## Deployment boundary

The proxy is intended to listen on loopback. Keep its generated `.env` token private. Remote access needs an authenticated, encrypted tunnel configured separately; avoid exposing the raw llama-server endpoint.

The project does not isolate model-generated code. Benchmark evaluation is disabled by default; `--evaluate` executes generated Python in a limited evaluator that is not a security sandbox. Use a separate disposable environment if code execution needs isolation.

Runtime files, model weights, personal configuration and logs are ignored by Git. The public-tree check detects common credential formats and home paths, but cannot prove that every secret has been removed. Inspect changes before publication.

## Reporting a vulnerability

If the published repository offers GitHub private vulnerability reporting, use that channel. Otherwise request a private contact channel from the maintainer without posting exploit details or secrets publicly. Never attach real tokens, tunnel credentials, private source code or unredacted logs.

Include the affected code or runtime version, a minimal synthetic reproduction and the expected impact. No security support lifetime or response time is currently promised.
