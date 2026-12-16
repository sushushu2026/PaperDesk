# Third-party licenses / 第三方许可

PaperDesk 整体发行采用 [GNU AGPLv3](LICENSE)。第三方组件仍遵循各自的许可证。以下条目说明 v1.1.7 的主要组件及其上游来源。

| 组件 | 版本 / 许可 | 上游 |
| --- | --- | --- |
| PyMuPDF | 2.2 / AGPL-3.0 | [PyMuPDF](https://github.com/pymupdf/PyMuPDF) |
| MuPDF | 1.28.6 / AGPL-3.0 | [MuPDF](https://mupdf.com/) |
| Python | 3.12.14 / PSF 与随附第三方许可 | [Python](https://www.python.org/downloads/release/python-31214/) |
| Tcl/Tk | Python 随附版本 / Tcl/Tk 许可 | [Tcl/Tk](https://www.tcl-lang.org/software/tcltk/license.html) |
| Node.js | 24.22.3 / MIT 与随附第三方许可 | [Node.js](https://github.com/nodejs/node/tree/v24.22.3) |
| MathJax | 3.2.2 / Apache-2.0 | [MathJax](https://github.com/mathjax/MathJax-src/tree/3.2.2) |
| PaddleOCR / PaddlePaddle / PaddleX | 3.7.0 / 3.3.1 / 3.7.2，Apache-2.0 | [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)、[PaddlePaddle](https://github.com/PaddlePaddle/Paddle)、[PaddleX](https://github.com/PaddlePaddle/PaddleX) |
| PP-FormulaNet-S | 模型卡标注 Apache-2.0 | [模型及权重](https://huggingface.co/PaddlePaddle/PP-FormulaNet-S) |
| ECDICT | MIT（随附原始版权声明） | [ECDICT](https://github.com/skywind3000/ECDICT) |
| PyInstaller | 6.22.3 / GPL 带打包例外 | [许可证](https://pyinstaller.org/en/stable/license.html) |
| Inno Setup | 构建工具及安装器运行时使用其自有许可 | [Inno Setup](https://jrsoftware.org/isinfo.php) |

## 完整许可资料

- [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) 汇总安装包所带的许可证、版权声明，以及对应版本 Node.js 和 Inno Setup 的许可文本。相同文本合并保留路径索引。
- [DEPENDENCIES.tsv](DEPENDENCIES.tsv) 列出打包中发现的 103 个 Python 分发元数据条目（包括同一依赖的多个副本）。许可字段来自包元数据，应与相应完整许可文本结合阅读。
- [SOURCE_CODE.md](SOURCE_CODE.md) 提供对应源码位置及版本说明。

## 范围与待核查事项

原始 v1.1.7 二进制制作于许可证调整前，内置 MIT 文件属于当时的自有代码声明。自本次调整起，项目整体发行声明采用 AGPLv3，安装包外部随附本文档及 AGPL 文本。后续构建包含新许可及上述清单。

模型目录标识与官方 PP-FormulaNet-S 模型卡一致，尚未将本地权重与上游具体提交哈希逐一比对。ECDICT 来源版本及其词条数据的上游权利仍需核实。原生 DLL、字体、运行时内嵌组件及 LGPL/MPL 源码与重链接义务仍需按实际发行文件完成检查。本清单不代表全部传递依赖的许可审计已经完成。

翻译服务由用户配置，使用相应供应商的服务条款；服务凭据及用户数据不随程序分发。
