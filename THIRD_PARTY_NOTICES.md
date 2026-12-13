# Third-party components

本仓库的脚本和文档使用 MIT License。模型权重、运行器和第三方服务具有各自的许可证。

- **llama.cpp**：来自 [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp)，运行器安装脚本下载固定 release。遵守下载包中的 LICENSE 及其依赖条款。本仓库不提交运行器二进制。
- **示例模型**：来自 [OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF](https://huggingface.co/OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF)，属于社区 GGUF 制品。本项目的 MIT License 不覆盖权重，也不代表模型仓库或基础模型的授权。使用或重新分发权重时查看上游当前许可证和模型卡。
- **Node.js、Python、Cloudflare Tunnel、Ollama**：独立安装或可选使用，不随本仓库分发。

`manifest.json` 固定了本次实测的模型 revision、文件大小与 SHA256，以及运行器 release 和下载包 SHA256。运行器校验值记录自本次使用的包，不是签名的上游认证声明。
