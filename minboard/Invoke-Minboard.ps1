#requires -Version 7.2
# 生成和复核共用同一 Python 环境。只从当前源码目录导入模块，调用者事先展开文件路径。
param([string]$Python, [string[]]$Arguments)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$local = Join-Path $root '.venv/Scripts/python.exe'
$prefix = @()
if ($Python) {
    $engine = (Get-Command $Python -CommandType Application -ErrorAction Stop).Source
} elseif (Test-Path -LiteralPath $local) {
    $engine = $local
} elseif (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue) {
    $engine = 'uv'
    $prefix = @('run','--offline','--python','3.12','--with-requirements',
                (Join-Path $root 'requirements-classic.txt'),'python')
} else {
    $engine = 'python'
}
Push-Location -LiteralPath $root
try {
    & $engine @prefix @Arguments
    $status = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $status
