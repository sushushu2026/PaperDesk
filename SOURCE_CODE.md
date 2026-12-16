# Corresponding source / 对应源码

PaperDesk 整体发行采用 [GNU AGPLv3](LICENSE)。完整源码、构建脚本和许可说明免费提供。

## PaperDesk v1.1.7

- 对应应用源代码及构建脚本：[v1.1.7 源码树](https://github.com/sushushu2026/PaperDesk/tree/v1.1.7)、[ZIP](https://github.com/sushushu2026/PaperDesk/archive/refs/tags/v1.1.7.zip)。
- 当前许可及维护说明：[主分支](https://github.com/sushushu2026/PaperDesk/tree/main)。
- 主程序位于 src，安装器位于 installer，构建脚本位于 scripts。
- 构建使用 Windows x64、Python 3.12.14、PowerShell 7.3+、Inno Setup 6、.NET Framework csc 以及与版本匹配的运行依赖。运行依赖校验值位于 scripts/runtime.sha256。
- 使用 `pwsh -NoProfile -File .\scripts\build-and-install.ps1 -PackageOnly -Version 1.1.7` 构建。依赖包需由维护者提供或依据上游来源重新取得。

## 第三方对应源码

| 组件 | 对应版本 | 官方源码或版本入口 |
| --- | --- | --- |
| PyMuPDF | 2.2 | [PyPI release](https://pypi.org/project/PyMuPDF/2.2/)、[upstream repository](https://github.com/pymupdf/PyMuPDF) |
| MuPDF | 1.28.6（打包内 mupdf_info.py 确认） | [upstream repository](https://github.com/ArtifexSoftware/mupdf)、[release archives](https://mupdf.com/releases/) |
| Node.js | 24.22.3 | [tag v24.22.3](https://github.com/nodejs/node/tree/v24.22.3)、[release source](https://nodejs.org/dist/v24.22.3/) |
| Python | 3.12.14 | [source release](https://www.python.org/downloads/release/python-31214/) |
| crc32c (LGPL) | 2.9.post0 | [PyPI release](https://pypi.org/project/crc32c/2.9.post0/) |
| python-bidi (LGPL) | 0.6.12 | [PyPI release](https://pypi.org/project/python-bidi/0.6.12/) |
| autocommand (LGPL) | 2.2.2 | [PyPI release](https://pypi.org/project/autocommand/2.2.2/) |
| certifi (MPL) | 2026.11.20 | [PyPI release](https://pypi.org/project/certifi/2026.11.20/) |
| tqdm (MPL/MIT) | 4.70.1 | [PyPI release](https://pypi.org/project/tqdm/4.70.1/) |

其他依赖的精确版本和版本页见 [DEPENDENCIES.tsv](DEPENDENCIES.tsv)。模型和字典来源见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 获取源码

发布接收者可以通过上述入口取得源码，或通过仓库 Issues 联系维护者索取对应版本源码及构建资料。仓库私有期间需向接收者提供等效源码访问；正式公开分发前应确认源码与二进制精确对应、可访问、包含必要构建及安装脚本，并落实 LGPL 等许可的替换/重链接要求。当前版本入口尚不构成已验证完整对应源码包，固定运行依赖包仍待发布，部分上游源码及原生组件的确切构建输入仍待核查。
