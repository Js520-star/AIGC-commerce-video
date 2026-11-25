[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$Video,
    [Parameter(Mandatory)] [string]$OutputDir,
    [string[]]$Dense = @(),
    [double]$Interval = 1,
    [double]$DenseInterval = 0.25,
    [int]$MaxFrames = 120,
    [string]$PythonPath,
    [string]$FFmpegDir,
    [switch]$Sheets
)

$ErrorActionPreference = 'Stop'
if (-not $PythonPath) {
    $bundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $bundled -PathType Leaf) {
        $PythonPath = $bundled
    } else {
        $python = Get-Command python.exe -All -ErrorAction SilentlyContinue |
            Where-Object { $_.Source -notmatch '\\Microsoft\\WindowsApps\\' } |
            Select-Object -First 1
        if ($python) { $PythonPath = $python.Source }
    }
}
if (-not $PythonPath) { throw '找不到可用的 Python 3.12+。请用 -PythonPath 提供解释器路径。' }
& $PythonPath -X utf8 -B -c 'import sys; sys.exit(sys.version_info < (3, 12))'
if ($LASTEXITCODE) { throw '需要能运行的 Python 3.12 或更新版本。' }
if ($Sheets) {
    & $PythonPath -X utf8 -B -c 'from PIL import Image'
    if ($LASTEXITCODE) { throw '合图需要 Pillow。可先不加 -Sheets 运行抽帧，或指定已安装 Pillow 的 Python。' }
}
if (-not $FFmpegDir -and (
    -not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue) -or
    -not (Get-Command ffprobe.exe -ErrorAction SilentlyContinue)
)) {
    $jianying = Join-Path $env:LOCALAPPDATA 'JianyingPro\Apps'
    $pair = Get-ChildItem -LiteralPath $jianying -Directory -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^\d+(\.\d+){2,3}$' -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'ffmpeg.exe')) -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'ffprobe.exe'))
        } | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
    if ($pair) { $FFmpegDir = $pair.FullName }
}
$previousPath = $env:Path
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($FFmpegDir) {
        $toolDir = (Resolve-Path -LiteralPath $FFmpegDir).Path
        foreach ($file in @('ffmpeg.exe', 'ffprobe.exe')) {
            if (-not (Test-Path -LiteralPath (Join-Path $toolDir $file) -PathType Leaf)) {
                throw "指定的工具目录缺少 $file"
            }
        }
        $env:Path = "$toolDir;$previousPath"
    }
    $script = Join-Path $PSScriptRoot '.agents\skills\commerce-video-replica\scripts\probe_local_v001.py'
    $culture = [Globalization.CultureInfo]::InvariantCulture
    $probeArgs = @($Video, '--output-dir', $OutputDir, '--interval', $Interval.ToString($culture),
        '--dense-interval', $DenseInterval.ToString($culture), '--max-frames', "$MaxFrames")
    foreach ($window in $Dense) { $probeArgs += @('--dense', $window) }
    if ($Sheets) { $probeArgs += '--sheets' }
    & $PythonPath -X utf8 -B $script @probeArgs
    if ($LASTEXITCODE) { throw "本地验证未完成，退出码 $LASTEXITCODE。如已生成部分文件，保留并使用新的版本目录重跑。" }
} finally {
    $env:Path = $previousPath
    Pop-Location
}
