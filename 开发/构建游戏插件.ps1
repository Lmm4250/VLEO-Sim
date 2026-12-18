param([Parameter(Mandatory=$true)][string]$GamePath,[Parameter(Mandatory=$true)][string]$BuildPath)
# Compile to a new directory. Never write inside the supplied reference game.
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$game=(Resolve-Path -LiteralPath $GamePath).Path
$out=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildPath)
if((Test-Path -LiteralPath $out) -or $out.StartsWith($game.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Choose a new empty output path outside the game.'}
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if(!(Test-Path -LiteralPath $compiler)){throw 'The .NET Framework 64-bit C# compiler is required.'}
$assemblyRoot=Join-Path $game 'KSP_x64_Data\Managed'
$names=@('Assembly-CSharp','Assembly-CSharp-firstpass','UnityEngine','UnityEngine.CoreModule','UnityEngine.InputLegacyModule','UnityEngine.PhysicsModule','UnityEngine.TextRenderingModule','UnityEngine.IMGUIModule','UnityEngine.ScreenCaptureModule','UnityEngine.UI','UnityEngine.UIModule','UnityEngine.ImageConversionModule')
$files=@($names|ForEach-Object {Join-Path $assemblyRoot "$_.dll"})
$files+=Join-Path $game 'GameData\000_Harmony\0Harmony.dll'
foreach($file in $files){if (!(Test-Path -LiteralPath $file -PathType Leaf)){throw "Missing reference $file"}}
$reference=@($files|ForEach-Object {"/reference:$_"})
$tools=Join-Path $root '工具'
$source=@(Get-ChildItem -LiteralPath $tools -Filter 'VLEO*.cs' -File |ForEach-Object {$_.FullName})
[void][System.IO.Directory]::CreateDirectory($out)
$oldTemp=$env:TEMP
$oldTmp=$env:TMP
try {
    $env:TEMP=$out
    $env:TMP=$out
    & $compiler /nologo /target:library /optimize+ /codepage:65001 "/out:$out\VLEOOrbitLab.dll" $reference $source
    if($LASTEXITCODE -ne 0){throw 'Engine compilation failed.'}
    & $compiler /nologo /target:exe /optimize+ /codepage:65001 /define:STAR_CLI "/out:$out\VLEOStarTracker.exe" "$tools\VLEOStarTracker.cs"
    if($LASTEXITCODE -ne 0){throw 'Star tracker compilation failed.'}
    & $compiler /nologo /target:library /optimize+ /codepage:65001 "/out:$out\VLEOChinese13.dll" $reference "$tools\zh13\Display.cs"
    if($LASTEXITCODE -ne 0){throw 'UI bridge compilation failed.'}
    Get-ChildItem -LiteralPath $out -File|Select-Object Name,Length
}finally{
    $env:TEMP=$oldTemp
    $env:TMP=$oldTmp
}
