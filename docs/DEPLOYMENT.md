# 部署方法

## 1. 准备环境和配置

本项目的实机路径针对 Apple Silicon macOS。使用 Python 3.10+、Node.js 20+、curl。模型和运行器均独立于 Ollama，后台入口只监听 127.0.0.1。

```sh
python3 modelctl.py setup
```

`config.json` 的路径相对于配置文件所在目录解析，也接受绝对路径和 `~`。`MODELKIT_CONFIG` 或命令行 `--config` 可以选择其他配置文件：

```sh
python3 modelctl.py --config /path/to/config.json status
```

重要参数：

| 参数 | 示例默认值 | 含义 |
|---|---|---|
| `model_path` | `models/...gguf` | 完整 GGUF 文件 |
| `server_binary` | `runtime/llama-b12977/llama-server` | llama.cpp 可执行文件 |
| `data_dir` | `data` | PID/端口状态、日志和测试结果 |
| `model_id` | `qwen4-35b-uncensored` | API 公开的模型名称 |
| `context_size` | 65536 | 系统提示、历史、工具与输出合计的上下文预算 |
| `idle_minutes` | 60 | 最后一轮请求结束后的滑动空闲窗口 |
| `proxy_port` | 8088 | 认证入口端口 |
| `service_label` | `local.qwen4.uncensored` | 项目自己的 LaunchAgent 标签 |

`setup` 生成 `.env`，其中包含随机 `MODELKIT_TOKEN`，文件权限为 600。代理支持同一密钥的 Bearer 与 `x-api-key`。不要把 `.env`、实际配置或带凭据的 plist 放进 Git。

## 2. 获取运行器和模型

```sh
python3 modelctl.py install-runtime
python3 modelctl.py download --workers 8
python3 modelctl.py inspect
```

`manifest.json` 固定本次使用的社区 GGUF revision 与校验值。下载器以 64MiB 区块下载，记录完成区块，验证 HTTP Content-Range，支持中断后继续；最终必须通过完整 SHA256 才改名为正式模型文件。已有正式文件也会校验，不仅检查文件名。

可使用已有本机代理加速：

```sh
python3 modelctl.py download --workers 8 --proxy http://127.0.0.1:7890
```

端口取决于自己的代理配置。项目不自动启用系统代理，不读取或提交 FlClash 订阅和节点凭据。

运行器安装器验证固定下载包 SHA256，并校验归档成员和链接不会逃出提取目录。已有下载包可以离线安装：

```sh
python3 modelctl.py install-runtime --archive /path/to/llama-b12977-bin-macos-arm64.tar.gz
```

模型约 36GB，另外需要下载区块、运行器和日志空间。已有模型和运行器时，直接配置其路径，跳过下载；不要为了整理仓库复制一份大权重。

换用其他 GGUF 时需自行取得权重并配置路径、ID；当前 `download` 仍下载 manifest 中的固定示例，不能只改文件名就获得另一个模型。其他架构、设备、运行器版本和量化需要重新验证。

## 3. 检查与启动

```sh
python3 modelctl.py doctor
python3 modelctl.py start --wait
python3 modelctl.py status
```

`doctor` 检查文件、可执行权限、Node、代理端口和 `--lazy-mode` / `--load-mode` 支持。未知参数或 `unknown architecture` 通常说明运行器与 GGUF 不匹配；先检查 `data/server.log`，不要通过升级现有 Ollama来替换本项目的独立运行器。

模型端口动态选择，记录在 `data/server-state.json`。不要把这个临时端口直接固定进客户端；长期入口使用认证代理。

## 4. 安装后台认证入口

```sh
python3 modelctl.py service-install
python3 examples/chat.py "写一个 Python add 函数"
```

安装器只管理自己的 `service_label`。已有同名服务如果不属于本项目会被拒绝。更新服务时先等待旧任务注销，再注册并检查 HTTP 入口就绪；有正在推理或加载的模型时拒绝重载。凭据位于本机 LaunchAgent，备份放在被忽略的 `data_dir`。

新项目和已有部署不能抢占同一个代理端口。尤其不要同时运行两个大型模型实例：它们会分别占内存。迁移已有服务前先确认其状态并停止旧实例，再启动新实例。

## 5. 公网和中转站（可选）

本项目不自动创建公网资源。可以用自己已有的 Cloudflare Tunnel 转发到 `http://127.0.0.1:8088`。不要直接暴露动态模型端口；公网 TLS 和本项目的认证入口共同使用。

Cloudflare 配置示例中的 ID、主机名和路径都需替换：

```yaml
tunnel: YOUR_TUNNEL_ID
credentials-file: /path/to/YOUR_TUNNEL_ID.json
ingress:
  - hostname: models.example.com
    service: http://127.0.0.1:8088
  - service: http_status:404
```

Cloudflare 的凭据、配置和账户由使用者管理，不放在仓库。更改本项目代理配置不需要重启现有 Ollama 或隧道。

中转站上游选择 **OpenAI / OpenAI 兼容渠道**，拉取 `/v1/models`。本服务不实现 Ollama 原生 `/api/tags` / `/api/chat`；用 Ollama 渠道类型拉列表会得到 404。

普通 OpenAI 客户端通常配置基础 URL 为 `https://models.example.com/v1`；部分中转站会自行加 `/v1`，其渠道基础地址应只填主机地址。以对应中转站的地址规则为准。

## 6. 协议与客户端

| 客户端类型 | 常用协议 |
|---|---|
| Codex | OpenAI Responses，`/v1/responses` |
| Claude Code | Anthropic Messages，`/v1/messages` |
| 其他编码 harness | 常见为 Chat Completions，需检查具体实现 |

代理保留当前 llama.cpp 的三个协议，并转换 Responses 指定函数的标准扁平 `tool_choice` 为该构建接受的嵌套格式。服务端支持某协议，不保证中转站能正确转发或转换，也不保证客户端完整工具循环兼容。

```sh
python3 modelctl.py protocols
```

协议探针会实际加载项目模型，并使用临时本机代理验证普通/流式响应、token counting 和工具回合。它不是完整 Claude Code/Codex 测试；运行前确认没有另一个大型模型正在占用资源。
