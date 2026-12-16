# PaperDesk · 文献阅读器

Windows x64 桌面阅读器，支持 PDF 文献库、选区翻译、公式识别、批注和 LaTeX 笔记。界面使用 Python、Tk 和 PyMuPDF，翻译桥接程序使用 C#。

## 安装

前往 [最新正式版](../../releases/latest) 的 Assets，按使用方式下载。仓库首次发布后入口生效。

| 文件 | 适用场景 | 数据 |
| --- | --- | --- |
| PaperDesk-vX.Y.Z-Setup.exe | 日常使用，创建桌面和开始菜单快捷方式，支持系统卸载 | 沿用 %LOCALAPPDATA% 下的 MoyeReader 和 RevisionDesk |
| PaperDesk-vX.Y.Z-Portable.zip | 完整解压至可写目录，运行 PaperDesk.exe，保留 portable.mode | 程序旁的 Data，包括翻译设置、文献库和临时文件 |
| SHA256SUMS.txt | 用 PowerShell 的 Get-FileHash 核对下载文件 | 校验传输完整性，安装包未签名 |

便携版不会自动搬迁旧库。移动前关闭程序并备份 Data，外部 PDF 路径需保持可用。换 Windows 账户后可能需要重新输入加密保存的密钥。请勿将安装版覆盖到便携版目录。

## 本地开发

使用 Windows 10/11 x64、PowerShell 7.3+、Python 3.11+、Git、Inno Setup 6 和系统 .NET Framework 4 的 64 位 csc.exe。可通过 ISCC_PATH 指定 ISCC.exe。无需单独安装 dotnet SDK。请在较短的路径下构建并留出足够磁盘空间。

| 路径 | 用途 |
| --- | --- |
| src/ | 主程序、翻译桥、资源及更新助手 |
| installer/ | Inno Setup 配置 |
| scripts/ | 构建、安装、校验和清理 |
| tests/ | 标题滚动、翻译及更新回归测试 |
| .github/workflows/release.yml | 标签发布工作流 |
| .local/ | 本地依赖、日志和可选的工作区安装，不入库 |
| .work/build/ | 构建临时目录 |
| publish/ | 最近一次打包的两个版本及校验文件 |

在根目录运行以下命令。默认版本来自 VERSION，修改版本时同步更新 src/build_info.py 供源码运行使用。打包时以命令行版本为准。

~~~powershell
pwsh -NoProfile -File .\scripts\build-and-install.ps1
~~~

脚本请求已知路径的旧实例正常退出，清理构建缓存，校验依赖，运行测试，构建并静默安装，最后清理中间文件。若有未保存内容阻止退出，先完成保存。成功构建后才替换上一次发布文件。安装日志见 .local/install.log。

- 仅打包可追加 `-PackageOnly`。
- 工作区测试安装可追加 `-WorkspaceOnly`，安装至 .local/installed，跳过系统快捷方式和注册表。直接运行其中的 PaperDesk.exe。该模式沿用安装版数据路径。
- 标准安装器支持 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`。
- 单独清理可运行 `pwsh -File .\scripts\clean.ps1`。追加 `-Published` 会同时删除 publish 中匹配命名的发布文件。保留用户数据、未识别文件和固定依赖。

## 首次发布

先核对 [第三方组件](THIRD_PARTY.md) 的分发条件。创建空 GitHub 仓库，将下列 OWNER/REPO 替换为仓库名。在 GitHub CLI 登录后执行，或在网页创建相同的预发布版本并上传依赖包。

~~~powershell
git init -b main
git add .github .gitignore src scripts tests installer VERSION README.md CHANGELOG.md LICENSE THIRD_PARTY.md
git status --short
git commit -m "Prepare PaperDesk for Windows releases"
git remote add origin https://github.com/OWNER/REPO.git
git push -u origin main
gh release create runtime-v1 .local/PaperDesk-runtime-v1.zip --target main --prerelease --title "Windows runtime v1"
git tag v1.1.7
git push origin v1.1.7
~~~

runtime-v1 是独立依赖预发布，包含原工程的 Python、Node、MathJax、OCR 模型、词典、Tk 和打包工具。保留原压缩包，校验值固定在 scripts/runtime.sha256。不要重压缩或加入 Git。新克隆在缺少本地包时从 origin 对应的公开仓库下载。scripts/seed.py 仅供维护者从已核查的运行目录和工具链重新生成依赖，变更时需同步修改依赖版本、哈希和工作流。

## 后续发版

更新 VERSION、变更日志及源码后执行，版本号按实际情况替换。只推送尚未使用的正式标签。

~~~powershell
git add -A
git status --short
git commit -m "Release v1.1.8"
git push origin main
git tag v1.1.8
git push origin v1.1.8
~~~

Actions 从标签读取版本并从 GITHUB_REPOSITORY 读取仓库名，写入构建副本，生成 Windows 程序和安装包版本信息，创建正式 Release 并上传三份文件。需要允许工作流写入 contents。

## 自动更新

发布版启动后异步检查公开仓库的最新正式版。也可选择 **设置 → 检查更新**。本地构建会识别 GitHub origin，也可传入 `-Repository OWNER/REPO`。未绑定仓库的构建不联网检查，首次启用需安装一次绑定后的版本。

程序按运行形态选择下载包，核对长度和 SHA-256 后等待主进程退出。安装版静默覆盖，便携版仅替换清单内的程序组件，保留 Data。若编辑或识别尚未结束，完成后再次检查更新即可继续。成功启动后回收更新文件，未完成的任务保留至少 24 小时，更新日志保留 7 天。存在未处理的回滚备份时保留该目录，便于恢复。不会清空文献、笔记或翻译历史。

## 许可

自有代码采用 [MIT](LICENSE)。第三方组件按各自许可证分发，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。
