# 参与贡献

感谢你愿意改进磁带标签生成器（TapeLabelMaker）。

## 提交 Issue

- 提交前先搜索现有 Issue，确认问题尚未被报告。
- 请尽量提供以下信息：
  - 版本号（例如 2.1.2）
  - Windows 版本和 Python 版本
  - 复现步骤
  - 期望结果与实际结果
  - 相关日志、报错信息或截图
  - 如果可以，请提供最小复现工程或最小示例
- 安全漏洞请不要公开提交 Issue，请按 [SECURITY.md](SECURITY.md) 中的方式私下报告。

## 开发环境

本项目面向 Windows 10/11、Python 3.10+，界面使用 Tkinter，依赖 Pillow。

```powershell
pip install -r requirements.txt
python TapeLabelMaker.py
```

## 提交 Pull Request

1. 从 `main` 创建分支，分支名建议能反映改动内容。
2. 一个 PR 只解决一个问题，避免混入无关的格式调整或重构。
3. 新增或修复功能后，请补充或更新相应测试。
4. 在本地运行完整测试，并确认通过。
5. 修改行为或使用方式时，请同步更新相关文档。
6. 提交代码时使用带签名的提交（DCO，见下文）。
7. 发起 PR 时说明改动目的、实现方式、测试结果以及关联的 Issue。

## 测试

请在仓库根目录运行：

```powershell
python -m unittest discover -s tests -t .
```

## 代码风格

- 遵循 PEP 8，使用 4 空格缩进，保持 UTF-8 编码。
- 保持现有模块划分；功能改动尽量小而聚焦，不做无关重构。
- 新增公开逻辑时请添加必要的注释、类型标注和单元测试。
- 不要删除或改写文件顶部的版权与 SPDX 许可证头；新增 Python 文件时请使用仓库现有格式：
  ```python
  # Copyright (c) 2026 DGAS
  # SPDX-License-Identifier: GPL-3.0-only
  ```
- 不要提交 `__pycache__/`、`release/`、构建中间产物或个人环境文件。

## 开发者原创声明（DCO）

本项目要求每个提交附带 Developer Certificate of Origin（DCO）签名。请在提交时使用：

```powershell
git commit -s
```

这样会在提交信息末尾添加：

```text
Signed-off-by: 你的名字 <你的邮箱>
```

`git commit -s` 表示你确认自己有权提交这份贡献，并同意将其按本项目的许可证提供。DCO 的完整说明见 <https://developercertificate.org/>。DCO 不是另行签署的 CLA。

## 许可证与贡献授权

本项目的许可证为 GPL-3.0（SPDX：`GPL-3.0-only`），完整条款见 [LICENSE](LICENSE)。

除非在提交前另有明确的书面约定，否则你向本项目提交的贡献将被视为在 GPL-3.0 下提供。提交贡献即表示你确认自己有权按该许可证授权并分发这些内容，也同意后续按照 GPL-3.0 的条款使用、修改和分发你的贡献。请在提交前确保没有引入无权使用的第三方代码、图像或其他素材。
