# 贡献指南

Python 控制层只使用标准库，代理使用 Node.js 内置模块。修改模型生命周期、状态或认证行为时运行：

```sh
python3 -m unittest discover -s tests -v
node relay/test_proxy.cjs
node relay/test_idle_lifecycle.cjs
python3 scripts/check_public_tree.py
```

测试使用临时假 GGUF 和假 HTTP 后端，不需要模型、GPU 或服务安装。真实模型的 benchmark/protocols 属于单独的硬件验证，不应放进普通 CI。

请用示例配置或合成输入描述问题，不提交 token、私人模型路径、隧道凭据或完整项目代码。修改默认运行参数时描述使用场景、测试环境和性能影响。
