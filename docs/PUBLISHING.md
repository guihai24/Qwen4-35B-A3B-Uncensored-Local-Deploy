# 发布到自己的 GitHub

本项目仓库为 [guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy](https://github.com/guihai24/Qwen4-35B-A3B-Uncensored-Local-Deploy)。以下步骤用于发布代码或将自己的副本发布到新仓库；先核对模型和运行器的上游条款。

## 发布前检查

```sh
python3 -m unittest discover -s tests -v
node relay/test_proxy.cjs
node relay/test_idle_lifecycle.cjs
python3 scripts/check_public_tree.py
git status --short
```

确认待提交内容中没有 `.env`、`config.json`、`.local`、模型、运行器或运行日志。内置检查识别常见 token 格式和本机 home 路径，不等于能发现所有秘密，仍需看实际待提交内容。

仓库应只包含代码、示例配置、公开文档、合成测试和已汇总的实测数据。`.local` 是本机交接记录，默认忽略；不要强制加入。MIT 只覆盖本项目代码和文档，不覆盖模型权重。

## 首次发布

在 GitHub 创建一个自己的空仓库，将下面的 owner/name 替换为实际值：

```sh
git add .
git diff --cached --stat
git commit -m "Initial Qwen4 uncensored local deployment guide"
git remote add origin https://github.com/YOUR_NAME/Qwen4-35B-A3B-Uncensored-Local-Deploy.git
git push -u origin main
```

如果目录尚未初始化 Git，先运行 `git init -b main`。如 GitHub 远程已有 README 或其他历史，先获取并按实际历史合并，不直接覆盖远程。

README 以中文为主，提供事实一致的 README.en.md；MIT 为代码许可证。后续可以补充不同硬件的实测、其他模型配置、完整客户端样例和版本发布；新增结果应写清环境和验证范围。

发布后用无凭据的全新 clone 检查上手步骤，并在 GitHub 亮、暗模式下复核 README、徽章和 Mermaid。CI 成功运行前不要添加 passing 徽章。
