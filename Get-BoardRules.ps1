#requires -Version 7.2
# 与 New-Classic.ps1 使用同一运行环境。默认仅做离线检查，-Native 显式要求在副本中重新验收。
[CmdletBinding()]
param(
    [Parameter(Position=0)][ValidateSet('list','plan','probe','check')][string]$Mode = 'list',
    [Parameter(Position=1)][string]$Path,
    [string]$Chip,
    [string]$Size,
    [string]$Python,
    [Nullable[int]]$SuggestTrack,
    [switch]$Native,
    [string]$Eda
)
$ErrorActionPreference = 'Stop'
$arguments = @('-m', 'minboard', 'rules', $Mode.ToLowerInvariant())
if ($Path) {
    $arguments += if ($Path -eq '-') { '-' } else {
        $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    }
}
if ($Chip) { $arguments += @('--chip', $Chip) }
if ($Size) { $arguments += @('--size', $Size) }
if ($null -ne $SuggestTrack) { $arguments += @('--suggest-track', [string]$SuggestTrack) }
if ($Native) { $arguments += '--native' }
if ($Eda) { $arguments += @('--eda', (Get-Command $Eda -CommandType Application -ErrorAction Stop).Source) }
& (Join-Path $PSScriptRoot 'minboard/Invoke-Minboard.ps1') -Python $Python -Arguments $arguments
exit $LASTEXITCODE
