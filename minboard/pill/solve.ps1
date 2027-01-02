# 单个工程独占本进程中的搜索缓存。固定源文件随生成器提供，不执行工程内的代码。
param(
    [Parameter(Mandatory)][string]$InputFile,
    [Parameter(Mandatory)][string]$OutputFile,
    [Parameter(Mandatory)][double]$WidthMm,
    [Parameter(Mandatory)][double]$HeightMm,
    [int]$Seed = 7, [int]$Rounds = 60,
    [string]$StartPaths, [ValidateRange(0,2)][int]$Effort = 1
)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion -lt [version]'7.2') { throw '自动布线需要 PowerShell 7.2 或更新版本' }
$files = @((Join-Path $PSScriptRoot 'ClassicRouter.cs'), (Join-Path $PSScriptRoot 'BundleRouter.cs'))
Add-Type -Path $files -CompilerOptions '/optimize+'
if ($StartPaths) {
    [ClassicRouter]::Improve($InputFile, $StartPaths, $OutputFile, $WidthMm, $HeightMm, $Effort)
} else {
    [ClassicRouter]::Solve($InputFile, $OutputFile, $WidthMm, $HeightMm, $Seed, $Rounds, 7, 83)
}
