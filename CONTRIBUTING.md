# 开发说明

Windows 构建需要 PowerShell 7.3+、Python 3.11+、Git、Inno Setup 6 和 .NET Framework csc.exe。

运行 `scripts/build-and-install.ps1 -PackageOnly` 构建安装版和便携版。运行时依赖包由维护者提供，校验值见 `scripts/runtime.sha256`。

测试位于 `tests/`。发布工作流在推送 `vX.Y.Z` 标签时运行。
