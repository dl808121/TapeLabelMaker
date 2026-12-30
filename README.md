# 磁带标签生成器（TapeLabelMaker）

面向 EF60 磁带标签的桌面编辑工具：用 Python + Tkinter + Pillow 写成，按 EF60 标签模板（2173 × 992 px，600 DPI，92 × 42 mm）的几何规格排版，支持 A/B 双面歌单、背景图、自动适配、撤销/重做、工程保存与带色彩管理的导出。

当前版本：2.1.2

![主界面](docs/screenshots/main.png)

## 功能

- **模板排版**：外框、开孔、字体字号、默认文案、黑色虚线切割线均按 EF60 模板规格实现
- **A/B 双面歌单**：每面最多 6 行，长歌名逐级缩小，超长单词断行，放不下时阻止导出并提示
- **背景图**：X/Y 移动、缩放、压暗、显示方式；可按背景亮度自动选黑/白字色与切割线颜色
- **原生预览**：按可用宽度等比缩放，改字不重算 600 DPI 全图，界面不卡
- **撤销/重做**：线性时间线，Ctrl+Z / Ctrl+Y
- **工程文件**：`.tapelabel.json` 保存全部参数，背景图复制到 `<工程名>_assets/`，整个文件夹可移动
- **导出**：PNG / JPEG / TIFF，RGB 或 CMYK，统一 600 DPI、2173 × 992 px、92 × 42 mm；RGB 嵌入 sRGB，CMYK 使用系统 ICC
- **MusicBrainz 导入**：Ctrl+M 在线搜索专辑/艺人，带曲目时长，导入后可手动切分 A/B 面
- **预设**：文字、切割线、背景样式等预设存放在 `presets/presets.json`，应用内可新建/更新/删除，也可用文本编辑器直接改

![预设效果](docs/screenshots/preset.png)

## 安装与运行

需要 Windows 10/11、Python 3.10+。

```powershell
pip install -r requirements.txt
python TapeLabelMaker.py
```

## 打包

```powershell
pip install -r requirements-build.txt
python build.py
```

产物为 `release\TapeLabelMaker\TapeLabelMaker.exe`（PyInstaller onedir，启动即用；`presets/` 会一并复制到产物目录）。程序支持 `--smoke-test <目录>`，会实例化界面、渲染默认标签并写出 `smoke_report.json`。

## 测试

```powershell
python -m unittest discover -s tests -t .
```

90 个单元测试，覆盖模板几何、排版与溢出、撤销重做、工程文件、背景处理、导出与 ICC、MusicBrainz 查询、预设与 UI 交互。

## 快捷键

| 操作 | 快捷键 |
|---|---|
| 新建 / 打开 / 保存 / 另存为 | Ctrl+N / Ctrl+O / Ctrl+S / Ctrl+Shift+S |
| 导出 | Ctrl+E |
| 撤销 / 重做 | Ctrl+Z / Ctrl+Y（或 Ctrl+Shift+Z） |
| MusicBrainz 导入 | Ctrl+M |
| 歌单换序 / 移到另一面 | Alt+↑、Alt+↓ / Alt+←、Alt+→ |
| 数值框提交 / 恢复 | Enter 或失焦提交；Esc 恢复上次有效值 |

## 工程与导出

- 工程文件为 UTF-8 JSON（`*.tapelabel.json`），包含 schema 版本、坐标、字体、颜色、背景参数、切割线参数与 A/B 歌单。
- 背景图保存时复制到 `<工程名>_assets/background.*`，工程中记相对路径；原图丢失时会提示并继续载入其余内容。
- 导出格式：PNG（RGB）、JPEG（RGB/CMYK）、TIFF（RGB/CMYK）。
- CMYK 默认使用系统检测到的印刷 ICC；不同印厂 profile 可能不同，可用环境变量 `TAPELABEL_CMYK_PROFILE` 指定印厂 ICC 后再导出打样。

## 目录结构

| 路径 | 说明 |
|---|---|
| `TapeLabelMaker.py` | 程序入口（DPI 感知、启动、`--smoke-test`） |
| `tapelabel/` | 核心模块：布局、渲染、导出、预设、工程、MusicBrainz 等 |
| `presets/presets.json` | 默认预设（可直接编辑） |
| `assets/` | 图标与 PyInstaller 版本资源 |
| `tests/` | 单元测试 |
| `build.py` / `requirements*.txt` | 打包脚本与依赖 |
| `docs/screenshots/` | 界面截图 |

## 已知限制

- 没有自动备份/崩溃恢复，需手动保存。
- 自动选字色按背景平均亮度选黑/白，明暗相间的复杂背景需手动调色或压暗。
- CMYK 使用系统或环境变量指定的 ICC，不提供 ICC 下拉选择；印刷前请打样。
- 没有多页合辑自动分页，也不按 C60/C90 时长自动推荐切分点。
- 未做自动更新；打包的 exe 未做代码签名。
- 仅支持 Windows（依赖 Tk 与系统色彩管理）。

## 许可证

[GPL-3.0](LICENSE)（GNU General Public License v3.0）

## 官方仓库与贡献

官方仓库地址：[https://github.com/dl808121/TapeLabelMaker](https://github.com/dl808121/TapeLabelMaker)

欢迎参与贡献，请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)；安全漏洞请按 [SECURITY.md](SECURITY.md) 私下报告。
