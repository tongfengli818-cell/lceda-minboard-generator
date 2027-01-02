#requires -Version 7.2
# 在工程根目录调用自带生成器。只生成新目录，路径以调用者的当前位置为准。
# 优先使用指定解释器或项目虚拟环境。本地 uv 缓存可用时也能直接离线运行。
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position=0)]
    [ValidateSet('C8','R8')][string]$Chip,
    [Parameter(Position=1)][string]$Size,
    [string]$Out,
    [string]$Python,
    [string]$Eda = 'lceda-pro',
    [string]$Viewer,
    [ValidateSet('balanced','thorough','first')][string]$Search = 'balanced'
)
$ErrorActionPreference = 'Stop'
$Chip = $Chip.ToUpperInvariant()
if (-not $Size) {
    $Size = if ($Chip -eq 'C8') { '53.34x22.86' } else { '73.66x30.48' }
}
if (-not $Out) {
    $Out = Join-Path $PSScriptRoot ('outputs/Classic-' + $Chip + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
$arguments = @('-m','minboard','--profile','classic-auto','--chip',"STM32F103${Chip}T6",
               '--size',$Size,'--eda',(Get-Command $Eda -CommandType Application -ErrorAction Stop).Source,
               '--search',$Search.ToLowerInvariant(),'--out',$Out)
if ($Viewer) { $arguments += @('--viewer-export',(Resolve-Path -LiteralPath $Viewer).Path) }
& (Join-Path $PSScriptRoot 'minboard/Invoke-Minboard.ps1') -Python $Python -Arguments $arguments
exit $LASTEXITCODE
