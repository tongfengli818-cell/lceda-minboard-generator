#requires -Version 7.2
# 首次安装只在解压目录内新建 .venv。已存在的环境、工程与系统 Python 一律不改。
[CmdletBinding()]
param([string]$Python, [string]$Eda = 'lceda-pro', [switch]$Offline)
$ErrorActionPreference = 'Stop'
$dest = Join-Path $PSScriptRoot '.venv'
$interpreter = Join-Path $dest 'Scripts/python.exe'
$requirements = Join-Path $PSScriptRoot 'requirements-classic.txt'
if (Test-Path -LiteralPath $dest) {
    throw '.venv 已存在。请在新解压的目录安装，或先用该环境执行 python -m minboard doctor。'
}
if (-not (Get-Command $Eda -CommandType Application -ErrorAction SilentlyContinue)) {
    throw '需要先安装嘉立创 EDA 专业版 CLI，或用 -Eda 指定 lceda-pro 程序。'
}
if (-not $Python -and (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue)) {
    # 保持实参数组，避免单个 --offline 在参数展开时被拆成逐个字符。
    [string[]]$options = @()
    if ($Offline) { $options += '--offline' }
    & uv venv @options --python 3.12 $dest
    if ($LASTEXITCODE -ne 0) { throw 'uv 建立环境失败。请检查 Python 3.12 与本机缓存。' }
    & uv pip install @options --python $interpreter -r $requirements
} else {
    if ($Offline) { throw '离线自动安装需要 uv 和本机缓存。已有环境可直接传给 Start-MinBoard.ps1。' }
    if ($Python) {
        & (Get-Command $Python -CommandType Application -ErrorAction Stop).Source -m venv $dest
    } elseif (Get-Command py -CommandType Application -ErrorAction SilentlyContinue) {
        & py -3.12 -m venv $dest
    } else {
        & (Get-Command python -CommandType Application -ErrorAction Stop).Source -m venv $dest
    }
    if ($LASTEXITCODE -ne 0) { throw '请核对所用的 Python 3.12 解释器。' }
    & $interpreter -m pip install -r $requirements
}
if ($LASTEXITCODE -ne 0) { throw '未能安装依赖。检查网络或缓存后，在全新目录重试。' }
& (Join-Path $PSScriptRoot 'minboard/Invoke-Minboard.ps1') -Python $interpreter -Arguments @('-m','minboard','doctor','--eda',$Eda)
exit $LASTEXITCODE
