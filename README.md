# Qwen4-35B-A3B-Uncensored-Local-Deploy

在 Mac 按需运行千问 4 无审核版<br />
保留编程缓存，空闲后释放模型资源

[![Python](https://img.shields.io/badge/Python-3.10%2B-2563EB?style=flat&logo=python&logoColor=white)](AGENTS.md)
[![Node](https://img.shields.io/badge/Node-20%2B-2563EB?style=flat&logo=nodedotjs&logoColor=white)](AGENTS.md)
[![macOS](https://img.shields.io/badge/macOS-Apple_Silicon-0891B2?style=flat&logo=apple&logoColor=white)](docs/DEPLOYMENT.md)
[![License](https://img.shields.io/badge/License-MIT-059669?style=flat&logo=opensourceinitiative&logoColor=white)](LICENSE)

[快速开始](#快速开始) · [日常命令](#日常命令) · [接入与生命周期](#接入与生命周期) · [实测表现](#实测表现) · [免责声明](#免责声明) · [English](README.en.md)

这套脚本面向本地编程：用 llama.cpp 在 Apple Silicon Mac 上运行社区
**Qwen4-35B-A3B-Uncensored-Q4_K_M**，通过认证 API 接入中转站和编码工具。

首次推理时加载模型，连续工作时保留缓存；最后一个请求完成后空闲 60 分钟，自动退出模型。
收工时也可以查看状态、主动停止，提前释放资源。部署独立于现有 Ollama。

> [!IMPORTANT]
> 本项目用于合法的编程、学习与研究。“Uncensored”不代表违法使用获得许可。
> 使用或部署前请阅读[免责声明](#免责声明)。

| 操作 | 直接运行 llama-server | 本项目 |
|---|---|---|
| 启动模型 | 手动启动进程 | 首次推理请求唤醒 |
| 编程间隔 | 自行管理进程与缓存 | 空闲 60 分钟内保留进程 |
| API 接入 | 配置服务与客户端 | 认证代理统一入口 |
| 安装复现 | 自行选择文件与版本 | manifest 固定版本与 SHA256 |

- 适合：Apple Silicon 上持续编程、单路推理与可排队请求。
- 不适合：要求多路并发、长输入秒级首响应或完全不占内存。

## 快速开始

- Apple Silicon macOS
- Git、Python≥3.10、Node≥20
- curl、约 36GB 模型及运行空间

示例经过 M3 Pro / 36GiB 实测；其他硬件需自行调整配置并验证。
本仓库不包含权重或运行器。可交给 Agent 从零部署，也可按手动步骤安装。

### 交给 AI Agent

完整复制下面提示词到能访问本机终端的编码 Agent 新对话中；它会先获取仓库，再按文档部署：

```text
请帮我在本机部署 Qwen4-35B-A3B-Uncensored。
仓库：https://github.com/guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy
先克隆到合适的工作目录并进入项目；已有副本则复用，不覆盖已有配置。
阅读 README.md、AGENTS.md 和 docs/DEPLOYMENT.md，再检查硬件、依赖、磁盘、端口和现有模型进程。
执行 setup；优先复用已有模型和运行器，否则按 manifest 下载并校验，避免重复加载大模型。
保护 .env，不打印或上传密钥；用 doctor 检查，再安装项目后台入口。
发送示例请求，验证状态与空闲停止；报告真实结果和未验证项。
```

### 手动部署

克隆项目并初始化；已有本地副本时跳过克隆：

```sh
git clone https://github.com/guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy.git
cd Qwen4-35B-A3B-Uncensored-Local-Deploy
python3 modelctl.py setup
```

这会生成被忽略的 `config.json` 和 `.env`，随机密钥不会打印。
已有 GGUF 和运行器时，编辑配置中的路径；支持绝对路径，无需再次下载。

缺少文件时安装固定运行器并下载模型：

```sh
python3 modelctl.py install-runtime
python3 modelctl.py download --workers 8
```

检查配置，再安装后台入口并发起第一次推理：

```sh
python3 modelctl.py doctor
python3 modelctl.py service-install
python3 examples/chat.py "写一个 Python add 函数"
```

后台入口安装成功的预期输出如下；安装入口本身不会加载模型：

```json
{
  "status": "installed",
  "label": "local.qwen4.uncensored",
  "idle_minutes": 60
}
```

> [!IMPORTANT]
> 默认入口为 `http://127.0.0.1:8088`。端口已占用时先改 `proxy_port`。
> 迁移已有部署时避免重复加载大模型；安装器不会接管同名的其他服务。

下载很慢时，可显式使用已有本机代理；不读取私人订阅或修改系统代理：

```sh
python3 modelctl.py download --proxy http://127.0.0.1:7890
```

## 日常命令

查看忙闲状态，不唤醒模型、不延长空闲时间：

```sh
python3 modelctl.py status
python3 modelctl.py status --json
```

`status` 适合直接阅读；`status --json` 供脚本读取。初始化后的 JSON 示例：

```json
{
  "status": "stopped",
  "idle_minutes": 60,
  "configured_context": 65536
}
```

- `stopped`：模型尚未加载，或已经退出。
- `idle_minutes`：最后一轮结束后，空闲 60 分钟自动退出。
- `configured_context`：配置的总上下文上限为 65536 tokens。

收工后提前释放模型；忙碌时普通停止会拒绝，中断当前推理需明确使用强制停止：

```sh
python3 modelctl.py stop
```

```sh
python3 modelctl.py stop --force
```

提前加载模型，或观察一分钟的内存变化：

```sh
python3 modelctl.py start --wait
python3 modelctl.py memory --seconds 60 --interval 5
```

保存空闲窗口并重载后台代理；仅执行 `idle` 不会更新已运行的代理：

```sh
python3 modelctl.py idle 60
python3 modelctl.py service-install
```

移除项目后台入口后，检查并停止可能仍在运行的模型：

```sh
python3 modelctl.py service-remove
python3 modelctl.py stop
```

## 接入与生命周期

```mermaid
flowchart LR
    Client["编码客户端或中转站"] -->|API 请求| Proxy["本地认证代理"]
    Proxy -->|按需启动与转发| Model["llama-server"]
    CLI["modelctl.py"] -.->|状态与停止| Model
```

- 最后一个请求完成后开始计时；新请求重置窗口，忙碌或排队时不退出。
- 空闲 60 分钟后退出模型；轻量代理仍运行，下次推理会重新加载。
- 窗口内保留缓存与模型内存；退出后释放资源，缓存随进程消失。
- 停止模型不禁用调用入口；状态查询与模型列表不会唤醒模型。

中转站上游选 **OpenAI 兼容**，默认模型 ID 为 `qwen4-35b-uncensored`。
客户端 API Base URL 为 `http://127.0.0.1:8088/v1`；密钥取自本地 `.env`。
远程使用需要自行配置认证隧道，仓库不包含个人域名或隧道凭据。

代理提供模型列表、Chat Completions、Responses、Messages 与 token counting。
Bearer 和 `x-api-key` 均可认证；实际推理能力依赖固定的 llama.cpp 构建。
不提供 Ollama 原生 `/api/tags` 或 `/api/chat`，选 Ollama 渠道会出现 404。
完整 Claude Code、Codex 或其他 harness 的持续编程会话尚未验证。

## 实测表现

M3 Pro / 36GiB，llama.cpp b12977，Q4_K_M，单并发、thinking 关闭：

| 场景 | 首内容时间 | 服务端生成速度 | 验证范围 |
|---|---:|---:|---|
| 三个短代码任务 | 0.46–0.86 秒 | 约 34 tokens/s | 合成行为检查 63/63 |
| 32K 配置，24540 输入 | 86.41 秒 | 30.06 tokens/s | 两组检查各 10/10 |
| 64K 配置，49863 输入 | 165.66 秒 | 29.49 tokens/s | 两组检查各 10/10 |

相同 9343-token 前缀间隔两分钟，缓存命中 9339 tokens，首内容从 36.99 秒降到 4.85 秒。
这项缓存测试使用中途的 15 分钟窗口；最终改为 60 分钟，未墙钟等待完整一小时。

首内容指客户端收到第一个非空片段；生成速度不包含读取长输入的时间。
64K 是总上下文预算，仅测试约 5 万输入；该档峰值 RSS 23.63GiB，Swap 增长约 814MiB。
测试时关闭了若干大应用，不能推断多 Agent 同开时的表现。详见 [实测与复现](docs/BENCHMARKS.md)。

<details>
<summary>配置、前台运行与开发检查</summary>

默认 `context_size=65536`、`parallel=1`、`idle_minutes=60`、`reasoning=off`。
路径相对配置文件目录解析。全部参数见 [示例配置](config.example.json)；权重与运行器见 [manifest](manifest.json)。

不装 LaunchAgent 时可前台运行；代理退出后模型可能仍在，需显式检查并停止：

```sh
python3 modelctl.py proxy
```

CPU 测试不下载模型、不使用 GPU、不安装后台服务：

```sh
python3 -m unittest discover -s tests -v
node relay/test_proxy.cjs
node relay/test_idle_lifecycle.cjs
python3 scripts/check_public_tree.py
```

配置了 macOS/Linux CI；Linux CPU 测试不代表 Linux GPU 部署验证。
真实模型验证可执行 `protocols` 与 `benchmark`；基准默认不执行生成代码。
`--evaluate` 会执行生成的 Python，有限评估器不是安全沙箱。

</details>

## 文档与排障

| 目标 | 文档 |
|---|---|
| 安装、迁移与认证 | [部署](docs/DEPLOYMENT.md) |
| 查看状态、停止与资源管理 | [日常操作](docs/OPERATIONS.md) |
| 理解缓存和退出机制 | [架构](docs/ARCHITECTURE.md) |
| 复现性能与编码检查 | [基准](docs/BENCHMARKS.md) |
| 贡献或发布到 GitHub | [贡献](CONTRIBUTING.md) · [发布](docs/PUBLISHING.md) |

| 问题 | 处理 |
|---|---|
| 拉模型列表返回 404 | 改用 OpenAI 兼容渠道，检查 API 路径 |
| 首响应很慢 | 检查冷加载、长输入和缓存命中，不只看生成速度 |
| 日常应用受影响 | 查看状态与内存；空闲时主动停止，或降低上下文 |

## 免责声明

本项目提供第三方社区模型的部署脚本与文档，供合法的编程、学习和研究使用。“Uncensored”仅为社区模型的名称或特性描述，不代表通过合规审查，也不代表维护者认可任何违法用途。

不得利用本项目或相关模型从事违反适用法律的行为，包括欺诈、侵犯隐私或知识产权、未经授权的攻击，以及生成或传播法律禁止的内容。维护者不支持、鼓励或协助此类用途。

使用者应自行核实并遵守其所在地及部署、提供服务所涉及的适用法律、第三方许可证和服务条款，对自身输入、生成内容、代码执行、传播及服务运营行为承担依法应承担的责任。对外开放服务时，运营者负责访问授权、滥用处置，以及依法应履行的内容和数据义务。

模型可能生成错误、不安全或侵权的内容；使用者应在执行、采用或传播前核验。本项目按 [MIT](LICENSE) 许可证“按原样”提供，不对模型或输出的正确性、安全性、适用性作保证。在适用法律允许的最大范围内，作者及贡献者不对使用、修改、部署或传播本项目及模型输出造成的损失承担责任。

本声明不修改 MIT 许可证的授权条件，也不授予第三方模型权重或其他组件的许可；相关条款见[第三方声明](THIRD_PARTY_NOTICES.md)。本声明不排除或限制依法不得排除或限制的责任，不能作为违法行为的免责依据，也不能保证任何主体免于依法追责。

## 许可证

代码与文档采用 [MIT](LICENSE)。模型权重和 llama.cpp 遵循各自上游条款，
见 [第三方声明](THIRD_PARTY_NOTICES.md)。安全问题见 [SECURITY.md](SECURITY.md)。
