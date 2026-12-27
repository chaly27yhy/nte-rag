<#
.SYNOPSIS
    构建「异环 RAG」Windows 单文件版与便携 ZIP。

.DESCRIPTION
    完整流程（任一步失败即中止）：
      1. 检查 Python 3.12 发行环境与 requirements.lock.txt 是否一致；
      2. 生成图标（如缺失）；
      3. 生成 Windows 版本资源（版本号取自 app/__init__.py，共享打包配置引用它）；
      4. 构建前密钥门禁：tools/secret_scan.py 扫描源码，发现开发期密钥即中止；
      5. PyInstaller 打包（tools/pyinstaller_runner.py，自动适配本机沙箱临时目录问题）；
      6. 构建后密钥门禁：扫描单文件版和整个便携目录，包含依赖与前端资源；
      7. 生成 SHA256SUMS.txt，核对本批次的两个附件和 ZIP 内容。

    用法：
        powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1
        powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1 -SkipTests

    说明：本脚本按 **Windows PowerShell 5.1** 编写（干净 Windows 上通常没有 pwsh 7，
    所以文档与用法里都写 powershell）。
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipSecretScan,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n[失败] $text" -ForegroundColor Red; exit 1 }
function Ok($text)   { Write-Host "[完成] $text" -ForegroundColor Green }

$python = if ($PythonExe) { $PythonExe } else { Join-Path $root '.venv\Scripts\python.exe' }
if (-not (Test-Path $python)) {
    Fail "未找到虚拟环境：$python`n请先创建环境并安装依赖（见 README 的开发说明）。"
}

Step '1/7 检查依赖'
$python = (Resolve-Path -LiteralPath $python).Path
& $python (Join-Path $root 'tools\release_checks.py') environment
if ($LASTEXITCODE -ne 0) { Fail '请用 Python 3.12 新建虚拟环境，安装 -r requirements-dev.txt -c requirements.lock.txt，再用 -PythonExe 指定它的解释器。' }
& $python -m pip check
if ($LASTEXITCODE -ne 0) { Fail '打包依赖不一致' }
& $python -c "import fastapi, uvicorn, httpx, bs4, lxml, trafilatura, ddgs, webview, PyInstaller; print('依赖检查通过')"
if ($LASTEXITCODE -ne 0) { Fail '依赖不完整，请执行 tools\pip_runner.py install -r requirements-dev.txt' }

Step '2/7 生成图标'
& $python (Join-Path $root 'tools\make_icon.py')
if ($LASTEXITCODE -ne 0) { Fail '图标生成失败' }

# 版本资源：不生成的话 Windows 属性面板里产品名/版本是空的。
# 每次构建都重新生成，保证和 app/__init__.py 的 __version__ 一致（不提交写死的副本）。
Step '3/7 生成 Windows 版本资源'
& $python (Join-Path $root 'tools\make_version_info.py')
if ($LASTEXITCODE -ne 0) { Fail '版本资源生成失败' }

if (-not $SkipSecretScan) {
    Step '4/7 构建前密钥扫描（源码）'
    & $python (Join-Path $root 'tools\secret_scan.py')
    if ($LASTEXITCODE -ne 0) { Fail '源码中发现疑似密钥，已中止构建' }
} else {
    Step '4/7 构建前密钥扫描（已按参数跳过）'
}

# 数据目录隔离必须在**任何** `python -m app.main` 调用之前生效：
# app.main 启动时会按 paths.data_dir() 建目录、读配置，不钉住这个变量就会碰到
# 用户真实的 %APPDATA%\NTE-RAG（下面收尾的 `--version` 也会走到那里）。
$env:NTE_RAG_DATA_DIR = Join-Path (Join-Path $root '.build_selftest') ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $env:NTE_RAG_DATA_DIR | Out-Null

if (-not $SkipTests) {
    Step '4.5/7 启动自检'
    $selftestLog = Join-Path $env:NTE_RAG_DATA_DIR 'selftest_stderr.log'
    # 刻意不使用管道：本机沙箱下「管道 + 原生程序」会触发访问拒绝，
    # 自检报告同时会写入 $env:NTE_RAG_DATA_DIR\selftest_report.json，便于后续核对。
    #
    # 但日志输出必须从 PowerShell 眼里挪走：自检会正常写 INFO 日志到 stderr，而
    # PowerShell 5.1 把原生程序的 stderr 包成 NativeCommandError。实测「管道」和
    # `2> 文件` 两种写法都会让**整个构建成功却以退出码 1 结束**（2026-09-23 真实踩到：
    # 产物与验证全过，构建脚本自己返回 1，调用方会误判成失败；单独 `> 日志` 只挡 stdout）。
    # 所以用 cmd 把 fd2 接到文件，PowerShell 完全看不到 stderr，同时又留下完整日志。
    $selftestCmd = '"' + $python + '" -m app.main --selftest 2>"' + $selftestLog + '"'
    cmd.exe /c $selftestCmd
    $selftestCode = $LASTEXITCODE
    $reportPath = Join-Path $env:NTE_RAG_DATA_DIR 'selftest_report.json'
    if ($selftestCode -ne 0) {
        if (Test-Path $selftestLog) {
            Write-Host '--- 自检 stderr（末尾 20 行）---' -ForegroundColor DarkGray
            Get-Content $selftestLog -Tail 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }
        }
        Fail "源码自检失败（退出码 $selftestCode）。报告：$reportPath"
    } else {
        & $python (Join-Path $root 'tools\release_checks.py') selftest $reportPath
        if ($LASTEXITCODE -ne 0) { Fail "源码自检报告未通过完整性检查：$reportPath" }
        Ok '源码自检通过'
    }
}

Step '5/7 PyInstaller 打包（单文件 + 便携目录两种形态）'
$buildName = 'windows-build-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$buildRoot = Join-Path $root 'build'
$runRoot = Join-Path $buildRoot $buildName
$workPath = Join-Path $runRoot 'work'
$stagedDist = Join-Path $runRoot 'output'
$env:TMP = Join-Path $runRoot 'tmp'
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force $env:TMP | Out-Null

# 单文件版：交付最方便，但启动时需要把自身解包到临时目录
& $python (Join-Path $root 'tools\pyinstaller_runner.py') --distpath $stagedDist --workpath $workPath --noconfirm 'NTE-RAG.spec'
if ($LASTEXITCODE -ne 0) { Fail 'PyInstaller 单文件打包失败' }
$exe = Join-Path $stagedDist 'NTE-RAG.exe'
if (-not (Test-Path $exe)) { Fail "未生成预期产物：$exe" }
Ok '单文件版打包完成'

# 便携目录版：不需要自解包，兼容性更好、启动更快
& $python (Join-Path $root 'tools\pyinstaller_runner.py') --distpath $stagedDist --workpath $workPath --noconfirm 'NTE-RAG-onedir.spec'
if ($LASTEXITCODE -ne 0) { Fail 'PyInstaller 便携目录打包失败' }
$dirExe = Join-Path $stagedDist 'NTE-RAG\NTE-RAG.exe'
if (-not (Test-Path $dirExe)) { Fail "未生成预期产物：$dirExe" }
Ok '便携目录版打包完成'

# 将项目许可和资料来源说明放在 exe 旁，解压后可以直接查看。
$noticeFiles = @('LICENSE', 'DATA_LICENSE.md', 'THIRD_PARTY_NOTICES.md')
foreach ($notice in $noticeFiles) {
    Copy-Item -LiteralPath (Join-Path $root $notice) -Destination (Split-Path -Parent $dirExe)
}

Step '6/7 构建后密钥扫描（单文件和整个便携目录）'
if (-not $SkipSecretScan) {
    & $python (Join-Path $root 'tools\secret_scan.py') --dist $exe
    if ($LASTEXITCODE -ne 0) { Fail '单文件 exe 中发现疑似密钥，请检查打包内容' }
    & $python (Join-Path $root 'tools\secret_scan.py') --dist (Join-Path $stagedDist 'NTE-RAG')
    if ($LASTEXITCODE -ne 0) { Fail '便携目录中发现疑似密钥，请检查打包内容' }
}

# 打成 zip，方便整体拷走。
# 注意：这里传的是**目录本身**而不是 `目录\*`。传 `\*` 时压缩包里没有顶层文件夹，
# 用户解压会把 2600 多个文件直接倒进当前目录（实测就是这个后果）；传目录本身
# 才会在压缩包里留下 NTE-RAG\ 这一层。
$zip = Join-Path $stagedDist 'NTE-RAG-onedir.zip'
Compress-Archive -LiteralPath (Join-Path $stagedDist 'NTE-RAG') -DestinationPath $zip
Ok ("便携目录已压缩：" + $zip)

Step '7/7 产物核对'
$stray = Get-ChildItem -LiteralPath $stagedDist -Recurse -Force |
         Where-Object { $_.Name -eq '.env' -or $_.Name -like '*.key' -or $_.Name -eq 'config.json' }
if ($stray) {
    $names = ($stray | ForEach-Object { $_.FullName }) -join "`n"
    Fail "dist 目录中出现了不应分发的文件：`n$names"
}

$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
& $python (Join-Path $root 'tools\release_checks.py') manifest $stagedDist
if ($LASTEXITCODE -ne 0) { Fail '未能生成本批次双产物 SHA256SUMS.txt' }
& $python (Join-Path $root 'tools\release_checks.py') check $stagedDist
if ($LASTEXITCODE -ne 0) { Fail '本批次校验清单或压缩包检查失败' }
$dirSize = [math]::Round(((Get-ChildItem -LiteralPath (Join-Path $stagedDist 'NTE-RAG') -Recurse -File |
            Measure-Object -Property Length -Sum).Sum / 1MB), 1)
# 压缩包大小要单独取：以前这里把「解压后的目录体积」当成了压缩包体积，
# 于是 40.6 MB 的 zip 被显示成 92.5 MB，容易让人以为分发体积很大。
$zipSize = [math]::Round((Get-Item $zip).Length / 1MB, 1)
$version = & $python -m app.main --version
if ($LASTEXITCODE -ne 0) { Fail '无法读取程序版本' }

# 通过检查后再呈现这一批完整产物，旧候选包及便携数据沿用原目录。
$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force $dist | Out-Null
$batchOut = Join-Path $dist $buildName
foreach ($directory in @($buildRoot, $runRoot, $stagedDist, $dist)) {
    $item = Get-Item -LiteralPath $directory -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { Fail "构建目录不能是目录链接：$directory" }
}
if ((Resolve-Path -LiteralPath $stagedDist).Path -ne $stagedDist -or
    (Resolve-Path -LiteralPath $dist).Path -ne $dist -or (Test-Path -LiteralPath $batchOut)) {
    Fail '构建输出目录不符合预期'
}
Move-Item -LiteralPath $stagedDist -Destination $batchOut
$exe = Join-Path $batchOut 'NTE-RAG.exe'
$dirExe = Join-Path $batchOut 'NTE-RAG\NTE-RAG.exe'
$zip = Join-Path $batchOut 'NTE-RAG-onedir.zip'
Write-Host ''
Write-Host '单文件版' -ForegroundColor Green
Write-Host "  产物   : $exe"
Write-Host "  体积   : $size MB"
Write-Host '便携目录版（推荐下载）' -ForegroundColor Green
Write-Host "  产物   : $dirExe（同目录 _internal\\ 必须一起拷贝）"
Write-Host "  解压体积: $dirSize MB"
Write-Host "  压缩包 : $zip（$zipSize MB）"
Write-Host "版本     : $version"
Write-Host "校验清单 : $(Join-Path $batchOut 'SHA256SUMS.txt')"
Write-Host ''
Write-Host '提示：两种形态都无需安装依赖。若希望数据跟随程序（便携模式），在 exe 同目录建一个空的 portable.flag 文件。' -ForegroundColor DarkGray
