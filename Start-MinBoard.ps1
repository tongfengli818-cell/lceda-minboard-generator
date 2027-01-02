#requires -Version 7.2
# 在系统分配的本机随机端口打开工作台。不会连接其他项目的后端或读取用户已打开的工程。
[CmdletBinding()]
param(
    [string]$Out,
    [string]$Python,
    [string]$Eda = 'lceda-pro',
    [string]$Viewer,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
if (-not $Out) { $Out = Join-Path $PSScriptRoot 'outputs/MinBoard' }
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
$client = Get-Command $Eda -CommandType Application -ErrorAction SilentlyContinue
if (-not $client) { throw '找不到 lceda-pro，请先安装嘉立创 EDA 专业版 CLI，或用 -Eda 指定程序。' }
$arguments = @('-m','minboard','studio','--out',$Out,'--eda',$client.Source)
if ($Viewer) { $arguments += @('--viewer-export',(Resolve-Path -LiteralPath $Viewer).Path) }
if ($NoBrowser) { $arguments += '--no-browser' }
& (Join-Path $PSScriptRoot 'minboard/Invoke-Minboard.ps1') -Python $Python -Arguments $arguments
exit $LASTEXITCODE
