[CmdletBinding()]
param(
    [string]$OutDir = "dist/windows/Resolver",
    [switch]$SkipBuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RustRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RepoRoot = Split-Path -Parent $RustRoot
$TargetDir = if ([System.IO.Path]::IsPathRooted($OutDir)) { $OutDir } else { Join-Path $RepoRoot $OutDir }

$DataHome = if ([string]::IsNullOrWhiteSpace($env:AUDITEXT_HOME)) {
    $RepoRoot
} else {
    (Resolve-Path -LiteralPath $env:AUDITEXT_HOME).Path
}
if (-not (Test-Path -LiteralPath $DataHome -PathType Container)) {
    throw "AUDITEXT_HOME no apunta a una carpeta: $DataHome"
}
if (Test-Path -LiteralPath (Join-Path $TargetDir ".env")) {
    throw "El destino ya contiene .env: $TargetDir. Elegi una carpeta sin credenciales."
}

function Invoke-CargoRelease {
    param([string]$ManifestPath)
    Push-Location (Split-Path -Parent $ManifestPath)
    try {
        & cargo build --release --manifest-path $ManifestPath
        if ($LASTEXITCODE -ne 0) {
            throw "cargo build fallo ($LASTEXITCODE) para $ManifestPath"
        }
    } finally {
        Pop-Location
    }
}

if (-not $SkipBuild) {
    Invoke-CargoRelease (Join-Path $RustRoot "Cargo.toml")
}

$ResolverExe = Join-Path $RustRoot "target/release/resolver-rs.exe"
if (-not (Test-Path $ResolverExe -PathType Leaf)) {
    throw "No se encontro $ResolverExe"
}

$VoiceExe = @(
    (Join-Path $DataHome "auditext-audio-v2.exe"),
    (Join-Path $RustRoot "experiments/audio-v2-rust/target/release/auditext-audio-v2.exe"),
    (Join-Path $DataHome ".cache/vosk/auditext-audio-v2.exe")
) |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
    Select-Object -First 1
if (-not $VoiceExe) {
    throw "No se encontro auditext-audio-v2.exe en AUDITEXT_HOME: $DataHome"
}

$VoskLibDir = Join-Path $DataHome ".cache/vosk/lib"
$LibVosk = Join-Path $VoskLibDir "libvosk.dll"
if (-not (Test-Path $LibVosk -PathType Leaf)) {
    throw "No se encontro $LibVosk"
}

$VoskModelSrc = Join-Path $DataHome ".cache/vosk/vosk-model-small-es-0.42"
if (-not (Test-Path (Join-Path $VoskModelSrc "conf/model.conf") -PathType Leaf)) {
    throw "No se encontro modelo Vosk valido en $VoskModelSrc"
}

$WhisperModel = Join-Path $DataHome ".cache/whisper/ggml-small-q8_0.bin"
if (-not (Test-Path -LiteralPath $WhisperModel -PathType Leaf)) {
    throw "No se encontro el modelo Whisper $WhisperModel"
}

# Whisper se enlaza estáticamente, salvo el runtime C++ de MinGW.
$WhisperRuntime = foreach ($Dll in @("libstdc++-6.dll", "libgcc_s_seh-1.dll", "libwinpthread-1.dll")) {
    $RuntimePath = & g++ "-print-file-name=$Dll"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $RuntimePath -PathType Leaf)) {
        throw "No se encontro $Dll del compilador MinGW"
    }
    $RuntimePath
}

$VoiceDest = Join-Path $TargetDir "vosk/bin"
$WhisperDest = Join-Path $TargetDir "models/whisper"
New-Item -ItemType Directory -Force -Path $VoiceDest, $WhisperDest | Out-Null
Copy-Item -LiteralPath $ResolverExe -Destination $TargetDir -Force
Copy-Item -LiteralPath $WhisperRuntime -Destination $TargetDir -Force
Copy-Item -LiteralPath $WhisperModel -Destination $WhisperDest -Force
Copy-Item -LiteralPath $VoiceExe -Destination $VoiceDest -Force

# Vosk utiliza sus propias DLLs MinGW, no las del ejecutable Resolver.
Get-ChildItem -LiteralPath $VoskLibDir -Filter "*.dll" -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $VoiceDest -Force
}

$ModelDestParent = Join-Path $TargetDir "models/vosk"
$ModelDest = Join-Path $ModelDestParent "vosk-model-small-es-0.42"
if (Test-Path $ModelDest) {
    Remove-Item -LiteralPath $ModelDest -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $ModelDestParent | Out-Null
Copy-Item -LiteralPath $VoskModelSrc -Destination $ModelDest -Recurse -Force

$Files = @(Get-ChildItem -LiteralPath $TargetDir -Recurse -File)
$TotalBytes = ($Files | Measure-Object -Property Length -Sum).Sum
$TotalMiB = [Math]::Round($TotalBytes / 1MB, 2)
$ExeMiB = [Math]::Round((Get-Item (Join-Path $TargetDir "resolver-rs.exe")).Length / 1MB, 2)
$VoiceMiB = [Math]::Round((Get-Item (Join-Path $VoiceDest "auditext-audio-v2.exe")).Length / 1MB, 2)
$DllBytes = (Get-ChildItem -LiteralPath $VoiceDest, $TargetDir -Filter "*.dll" -File | Measure-Object -Property Length -Sum).Sum
$DllMiB = [Math]::Round($DllBytes / 1MB, 2)
$ModelBytes = (Get-ChildItem -LiteralPath $ModelDest -Recurse -File | Measure-Object -Property Length -Sum).Sum
$ModelMiB = [Math]::Round($ModelBytes / 1MB, 2)
$WhisperMiB = [Math]::Round((Get-Item (Join-Path $WhisperDest "ggml-small-q8_0.bin")).Length / 1MB, 2)

Write-Host "Paquete Resolver generado en: $TargetDir"
Write-Host "  resolver-rs.exe:       $ExeMiB MiB"
Write-Host "  auditext-audio-v2.exe: $VoiceMiB MiB"
Write-Host "  DLLs Vosk y MinGW:     $DllMiB MiB"
Write-Host "  Modelo Vosk (es):      $ModelMiB MiB"
Write-Host "  Modelo Whisper:        $WhisperMiB MiB"
Write-Host "  Total ($($Files.Count) archivos):  $TotalMiB MiB"
