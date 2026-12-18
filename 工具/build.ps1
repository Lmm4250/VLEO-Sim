$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$env:TEMP=$PSScriptRoot
$env:TMP=$PSScriptRoot
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$m=Join-Path $root 'KSP-RO\KSP_x64_Data\Managed'
$names=@('Assembly-CSharp','Assembly-CSharp-firstpass','UnityEngine','UnityEngine.CoreModule','UnityEngine.InputLegacyModule','UnityEngine.PhysicsModule','UnityEngine.TextRenderingModule','UnityEngine.IMGUIModule','UnityEngine.ScreenCaptureModule','UnityEngine.UI','UnityEngine.UIModule','UnityEngine.ImageConversionModule')
$refs=@($names | ForEach-Object {"/reference:$m\$_.dll"})
$refs+="/reference:$root\KSP-RO\GameData\000_Harmony\0Harmony.dll"
$srcs=@(Get-ChildItem -LiteralPath $PSScriptRoot -Filter 'VLEO*.cs' -File | ForEach-Object {$_.FullName})
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:library /optimize+ /codepage:65001 "/out:$PSScriptRoot\VLEOOrbitLab.dll" $refs $srcs
if($LASTEXITCODE -ne 0){throw 'Failed to build VLEOOrbitLab'}
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe /optimize+ /codepage:65001 /define:STAR_CLI "/out:$PSScriptRoot\VLEOStarTracker.exe" "$PSScriptRoot\VLEOStarTracker.cs"
if($LASTEXITCODE -ne 0){throw 'Failed to build the star tracker kernel'}

$target=Join-Path $root "KSP-RO\GameData\VLEOOrbitLab"
New-Item -ItemType Directory -Force -Path "$target\Plugins" | Out-Null
Copy-Item -LiteralPath "$PSScriptRoot\VLEOOrbitLab.dll" -Destination "$target\Plugins\VLEOOrbitLab.dll"
foreach($cfg in Get-ChildItem -LiteralPath $PSScriptRoot -Filter 'VLEO*.cfg' -File) {
  Copy-Item -LiteralPath $cfg.FullName -Destination $target
}
