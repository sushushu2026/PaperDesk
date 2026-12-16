# PaperDesk

面向学术文献阅读的 Windows 桌面 PDF 阅读器，提供文献管理、翻译、公式识别与阅读笔记功能。

## 功能

- 管理 PDF 文献，浏览目录与页面
- 选中文本并调用翻译服务
- 识别和查看数学公式，复制 LaTeX
- 添加批注、整理阅读笔记
- 支持深色与浅色主题

## 下载与安装

在 [Releases](../../releases) 页面下载所需版本。

| 版本 | 使用方式 |
| --- | --- |
| Setup | 运行安装程序，支持快捷方式和卸载 |
| Portable | 解压完整压缩包，运行 PaperDesk.exe |

便携版将数据保存在程序旁的 Data 目录。请将其解压到有写入权限的位置。移动前请关闭程序并备份 Data。

发布文件可通过 SHA256SUMS.txt 校验。翻译服务需要根据所选服务配置相应凭据。

## 使用

1. 添加 PDF 文件并打开文献。
2. 选择正文进行翻译，或使用公式识别工具。
3. 在辅助面板查看批注、公式和阅读笔记。

## 开发

项目使用 Python、Tk、PyMuPDF 和 C#。Windows 构建配置位于 `scripts/`，安装器配置位于 `installer/`。构建依赖和发布方式见 [开发说明](CONTRIBUTING.md)。

## 许可

项目整体发行采用 [AGPL-3.0](LICENSE)。第三方组件遵循各自许可，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。
