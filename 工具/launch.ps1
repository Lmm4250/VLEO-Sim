param(
  [ValidateSet('KSP-RO')][string]$Instance='KSP-RO',
  [switch]$Reference,[switch]$IdealFeedback,[switch]$PlanOnly,[switch]$Rocket,[switch]$Controller,[ValidateRange(1,2000000000)][int]$Seed=20240509,
  [switch]$Menu, [switch]$Test, [switch]$ExitAfterTest, [switch]$NoDrag, [switch]$NoLight, [switch]$GPS,
  [switch]$NoSurface, [switch]$Baseline, [switch]$NadirCamera, [switch]$StockSas, [switch]$LocalControl,
  [ValidateRange(0.000001,5)][double]$MaxTorque=0.20,
  [ValidateRange(0.00001,100)][double]$MaxMomentum=12,
  [ValidateRange(0,5)][double]$WingArea,
  [switch]$LargeBus, [switch]$NoMagnet, [switch]$Drift, [switch]$InertiaTest, [switch]$Slew,
  [ValidateRange(-1,1)][double]$WheelFill=0,
  [ValidateRange(0,0.2)][double]$Dipole=0.2,
  [ValidateRange(0,5)][int]$Aero=2,
  [ValidateSet('MSIS00','MSIS21')][string]$Atmosphere='MSIS21',
  [switch]$Inspect,[switch]$Lap,[switch]$Desk,[switch]$DeskTest,[switch]$Sample,
  [ValidateRange(1,8)][int]$BatchRate=1,
  [ValidateRange(150,300)][double]$Km=225,
  [ValidateRange(150,300)][double]$Apo,
  [ValidateRange(0,180)][double]$Inclination=90,
  [ValidateRange(0,360)][double]$Lan=42.04,
  [ValidateRange(0,360)][double]$Phase=32.4,
  [ValidateRange(60,2350000000)][double]$Ut=2314872000,
  [ValidateRange(5,7200)][double]$Seconds=180,
  [ValidateRange(0,5)][double]$Cd=2.2,
  [ValidateRange(0,2)][double]$Cr=1.3,
  [ValidateRange(0,100)][double]$Area=0
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$g=Join-Path $root $Instance
$exe=Join-Path $g 'KSP_x64.exe'
$gd=Join-Path $g 'GameData'
$here=[Globalization.CultureInfo]::InvariantCulture
if(!$PSBoundParameters.ContainsKey('Lan') -and $Ut -eq 2315044800){$Lan=44.011247}
if(!$PSBoundParameters.ContainsKey('Apo')){$Apo=$Km}
if($Apo -lt $Km){throw 'Apogee is below perigee'}
function Format-LabNumber([double]$n){$n.ToString('R',$here)}
if(!$PlanOnly -and (Get-Process -Name 'KSP_x64' -ErrorAction SilentlyContinue)){throw 'KSP is already running. Please quit the other instance first.'}
if(!(Test-Path -LiteralPath $exe -PathType Leaf) -or !(Test-Path -LiteralPath "$gd\RealSolarSystem") -or !(Test-Path -LiteralPath "$gd\RSS-Textures") -or !(Test-Path -LiteralPath "$gd\VLEOOrbitLab\Plugins\VLEOOrbitLab.dll")){throw 'Incomplete RSS lab installation.'}
$nbody=Test-Path -LiteralPath "$gd\Principia\Windows\x64\principia.dll"
$decay=Test-Path -LiteralPath "$gd\SpaceWeatherAndAtmosphericOrbitalDecay"
if(!$nbody -or $decay -or !(Test-Path -LiteralPath (Join-Path $gd 'RealismOverhaul'))){throw 'Conflicting or missing orbit physics profiles.'}
if ($nbody -and (!(Test-Path -LiteralPath "$g\VLEOAtmosphere_x64.dll") -or !(Test-Path -LiteralPath "$gd\VLEOOrbitLab\PluginData\spaceweather.csv"))) {throw 'Missing MSIS or weather data.'}
$env:TEMP=Join-Path $g 'LabTemp'
$env:TMP=$env:TEMP
$env:HWMPATH=Join-Path $gd 'VLEOOrbitLab\PluginData'
# Unity is a GUI process. No console for the Fortran runtime to preconnect.
$env:GFORTRAN_STDIN_UNIT='-1'
$env:GFORTRAN_STDOUT_UNIT='-1'
$env:GFORTRAN_STDERR_UNIT='-1'
if(!$PlanOnly){New-Item -ItemType Directory -Path $env:TEMP,"$g\OrbitData","$g\Logs" -Force | Out-Null}
$params=@('-logFile',('"'+$g+'\Logs\Unity-lab.log"'))
if($Rocket){
  if($Instance -ne 'KSP-RO' -or $Menu -or $Controller){throw 'The rocket sandbox requires KSP-RO without the satellite controller.'}
  $params+=@('-vleorocket',"-vleout=$(Format-LabNumber $Ut)")
} elseif(!$Menu){
  $params+=@("-vleodemo=$(Format-LabNumber $Km)","-vleoinc=$(Format-LabNumber $Inclination)","-vleolan=$(Format-LabNumber $Lan)","-vleophase=$(Format-LabNumber $Phase)","-vleout=$(Format-LabNumber $Ut)","-vleoseconds=$(Format-LabNumber $Seconds)","-vleocd=$(Format-LabNumber $Cd)","-vleocr=$(Format-LabNumber $Cr)","-vleoarea=$(Format-LabNumber $Area)")
  if($NoDrag -or $Aero -eq 0){$params+='-vleonodrag'}
  $params+="-vleoapo=$(Format-LabNumber $Apo)"
  if($nbody -and !$LargeBus){
    if($Ut -notin 2314872000,2315044800){throw 'Use either archived UTC day for the 2U environment.'}
    if(!(Test-Path -LiteralPath "$root\数据\天体星历\sun_moon.csv")){throw 'Stellar observer ephemeris unavailable.'}
    if(!(Test-Path -LiteralPath "$g\VLEOVleo_x64.dll")){throw 'Missing 2U library'}
    if(!(Test-Path -LiteralPath "$g\VLEO42_x64.dll")){throw 'Missing NASA 42 library'}
    if(!(Test-Path -LiteralPath "$PSScriptRoot\IRI2020\VLEOIRI.exe")){throw 'Missing IRI2020 ionosphere helper.'}

    foreach($piece in '配置\physics.ini','配置\camera.ini','配置\uncertainty.ini','工具\desk13.py','工具\desk13.tsv','工具\parameters.tsv','工具\telemetry.tsv',
       '数据\地球定向\earth.csv','数据\地球定向\harmonics.bin','数据\地球定向\tides.bin','工具\NASA42\upstream\Model\Skymap07.txt',
       '工具\VLEOStarTracker.exe','runtime\python.exe','runtime\python314.dll','runtime\python314._pth','工具\pathbridge.ps1',
       'KSP-RO\VLEOEarth_x64.dll','KSP-RO\GameData\VLEOOrbitLab\VLEOZCube.cfg','KSP-RO\GameData\VLEOOrbitLab\PluginData\Earth_ALB_2018_CERES_All_1x1.csv') {
      $needed=Join-Path $root $piece
      if(!(Test-Path -LiteralPath $needed -PathType Leaf) -or (Get-Item -LiteralPath $needed).Length -le 0){throw "缺少仿真文件 $piece，请完整解压后再启动。"}
    }
    if($Reference){$params+='-vleorigid'}
    if($Atmosphere -eq 'MSIS21'){
      if(!(Test-Path -LiteralPath "$g\nrlmsis21.dll") -or !(Test-Path -LiteralPath "$env:HWMPATH\msis21.parm")){throw 'Missing NRLMSIS 2.1 model.'}
      $params+='-vleomsis21'
    }
    if($IdealFeedback){$params+='-vleoideal'}
    if($Controller){
      if(!$GPS -or $Drift -or $InertiaTest -or $Reference -or $IdealFeedback){throw 'Local controller requires GPS and sensor feedback.'}
      foreach($file in "$root\runtime\python.exe","$PSScriptRoot\live.py","$root\控制器\本机控制器.py"){
        if(!(Test-Path -LiteralPath $file)){throw "Missing $file"}
      }
      $params+='-vleocontroller'
    }
    $params+="-vleoseed=$Seed"
    if(!$Reference){
      if(!(Test-Path -LiteralPath "$g\VLEOWind_x64.dll")){throw 'Missing HWM14 library'}
      foreach($part in 'dwm07b104i.dat','gd2qd.dat','hwm123114.bin'){
        if(!(Test-Path -LiteralPath "$env:HWMPATH\$part")){throw "Missing $part"}
      }
    }
    $params+=@('-vleo2u',"-vleoaero=$Aero","-vleofill=$(Format-LabNumber $WheelFill)","-vleodipole=$(Format-LabNumber $Dipole)")
    if($NoMagnet){$params+='-vleonomag'}
    if($Slew){$params+='-vleoslew'}
    if($Desk -or $DeskTest){$params+='-vleodesk'}
    if($DeskTest){
      if(!$Test -or !$ExitAfterTest){throw 'DeskTest needs Test ExitAfterTest'}
      $params+='-vleodesktest'
    }
    if($Inspect){if(!$Test){throw 'Exterior diagnostics require -Test'};$params+='-vleoinspect'}
    if($Sample){$params+='-vleosample'}
    if($Lap){$params+='-vleolap'}
    if($BatchRate -gt 1){
      if(!$Test -or !$ExitAfterTest -or !$NoSurface){throw 'BatchRate requires Test ExitAfterTest NoSurface'}
      $params+="-vleobatch=$BatchRate"
    }
    if($Drift){$params+='-vleodrift'}
    if($InertiaTest){
      if(!$Test -or !$NoDrag -or !$NoLight -or !$Drift){throw 'InertiaTest requires Test NoDrag NoLight Drift'}
      $params+='-vleopulse'
    }
    if(!$PSBoundParameters.ContainsKey('MaxTorque')){$MaxTorque=.001}
    if(!$PSBoundParameters.ContainsKey('MaxMomentum')){$MaxMomentum=.003}
  }
  if($NoLight){$params+='-vleonosrp'}
  if($NoSurface){$params+='-vleonosurface'}
  if($Baseline){$params+='-vleobaseline'}
  if($NadirCamera){$params+='-vleonadir'}
  if($StockSas){$params+='-vleosas'}
  if($LocalControl){$params+='-vleolocal'}
  if($PSBoundParameters.ContainsKey('WingArea')){$params+="-vleowing=$(Format-LabNumber $WingArea)"}
  $params+=@("-vleotorque=$(Format-LabNumber $MaxTorque)","-vleohmax=$(Format-LabNumber $MaxMomentum)")
  if($GPS){
    if(!$nbody -or $Ut -notin 2314872000,2315044800 -or !(Test-Path -LiteralPath "$gd\KerbalGPS")){throw 'Select Principia and UTC noon on 2024-05-09 or 2024-05-11 for GPS.'}
    $params+='-vleogps'
  }
}
if($PlanOnly){
  Write-Output (ConvertTo-Json -Compress -InputObject @{Instance=$Instance;Executable=$exe;Arguments=$params})
  return
}

$shortcut=$null
try {
  if($root -match '[^\x20-\x7e]|[\[\]*?]' -or $root.Length -gt 65) {
    . "$PSScriptRoot\pathbridge.ps1"
    $shortcut=Get-VleoPathLink $root
    $g=Join-Path $shortcut $Instance
    $exe=Join-Path $g 'KSP_x64.exe'
    $params[1]='"'+$g+'\Logs\Unity-lab.log"'
    $env:TEMP=Join-Path $g 'LabTemp'
    $env:TMP=$env:TEMP
  }
if($Test){
  $params+=@('-vleotest','-screen-fullscreen','0','-screen-width','1600','-screen-height','900','-noaudio')
  if($ExitAfterTest){$params+='-vleoexit'}
  ${env:HWMPATH}="GameData/VLEOOrbitLab/PluginData"
  $p=Start-Process -FilePath $exe -WorkingDirectory $g -ArgumentList $params -PassThru -WindowStyle Hidden
} else {
  ${env:HWMPATH}="GameData/VLEOOrbitLab/PluginData"
  $p=Start-Process -FilePath $exe -WorkingDirectory $g -ArgumentList $params -PassThru -WindowStyle Normal
}

} catch {
  if($shortcut){Clear-VleoPathLink $shortcut $root}
  throw
}
if($shortcut) {
  $arguments=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"' + $PSScriptRoot + '\pathbridge.ps1"'),'-GameProcess',$p.Id,'-AliasPath',('"' + $shortcut + '"'))
  Start-Process -FilePath "$PSHOME\powershell.exe" -WorkingDirectory $root -ArgumentList $arguments -WindowStyle Hidden
}
Write-Output ("KSP PID {0} | {1}" -f $p.Id,$g)
