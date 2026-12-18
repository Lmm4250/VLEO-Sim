# Windows PowerShell 5.1. Preserve the real installation. Only a newly created junction is disposable.
param([string]$AliasPath,[int]$GameProcess)
function Get-VleoPathLink([string]$RealRoot) {
    $rootVolume=[IO.Path]::GetPathRoot($RealRoot)
    $linkAncestor=Split-Path -Parent $RealRoot
    while($linkAncestor -and ($linkAncestor.Length -gt 55 -or $linkAncestor -match '[^\x20-\x7e]')) {
        if([IO.Path]::GetPathRoot($linkAncestor) -eq $linkAncestor){ $linkAncestor=$null;break }
        $linkAncestor=Split-Path -Parent $linkAncestor
    }
    $choices=@($env:VLEO_LINK_HOME)
    if($rootVolume -match '^[A-Z]:\\$') {
        $choices+=@((Join-Path $rootVolume 'Apps'),$linkAncestor,$rootVolume)
    }
    $choices+=@($env:LOCALAPPDATA)
    foreach($parent in $choices) {
        if([string]::IsNullOrEmpty($parent) -or $parent -notmatch '^[A-Z]:\\' -or $parent.Length -gt 57 -or $parent -match '[^\x20-\x7e]|[\[\]*?]' -or !(Test-Path -LiteralPath $parent -PathType Container)){continue}
        $folder=Join-Path $parent ('VLEO-'+[Guid]::NewGuid().ToString('N').Substring(0,16))
        if(Test-Path -LiteralPath $folder){continue}
        try {
            New-Item -ItemType Junction -Path $folder -Target $RealRoot -ErrorAction Stop | Out-Null
            $p=Get-Item -LiteralPath $folder -Force -ErrorAction Stop
            if($p.LinkType -eq 'Junction' -and $p.Target.Count -eq 1 -and $p.Target[0] -eq $RealRoot -and (Test-Path -LiteralPath (Join-Path $folder 'KSP-RO\KSP_x64.exe'))){return $folder}
        } catch { continue }
    }
    throw 'Cannot create a temporary ASCII path. Extract the VLEO folder to a short writable ASCII-only path, such as D:\VLEO.'
}
function Clear-VleoPathLink([string]$AliasPath,[string]$RealRoot) {
    if([string]::IsNullOrEmpty($AliasPath) -or (Split-Path $AliasPath -Leaf) -notmatch '^VLEO-[0-9a-f]{16}$'){return}
    $p=Get-Item -LiteralPath $AliasPath -Force -ErrorAction SilentlyContinue
    if($null -eq $p -or $p.LinkType -ne 'Junction' -or $p.Target.Count -ne 1 -or $p.Target[0] -ne $RealRoot){return}
    if([IO.Path]::GetFullPath($AliasPath) -ne $p.FullName -or $p.FullName -eq $RealRoot){return}
    # Non-recursive. Directory.Delete on a reparse point removes only the link.
    [IO.Directory]::Delete($p.FullName,$false)
}
if($AliasPath -and $GameProcess -gt 0) {
    $p=Get-Process -Id $GameProcess -ErrorAction SilentlyContinue
    if($p -and $p.ProcessName -eq 'KSP_x64') { $p.WaitForExit() }
    Clear-VleoPathLink $AliasPath (Split-Path -Parent $PSScriptRoot)
}

