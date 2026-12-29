# 更新日志

本文件记录 TapeLabelMaker 的重要变更。

## [2.1.2] - 2026-12-30

### Added

- 新增开源社区准备文件：`CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、Issue/PR 模板和 GitHub Actions CI。
- 所有 Python 源文件增加版权与 SPDX（`GPL-3.0-only`）标识头。

### Changed

- 项目许可证切换为 GPL-3.0，并更新 README 中的许可证说明。

### Fixed

- 背景图 X/Y 移动范围不再固定限制在 ±20 mm，改为按图片尺寸、显示方式和缩放动态计算，超大图也可移动到恰好完全离开画布的位置。
