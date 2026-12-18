param([Parameter(Mandatory=$true)][int]$GameId,[ValidateRange(5,150)][int]$Samples=65)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$g=Get-Process -Id $GameId
if($g.ProcessName -ne 'KSP_x64'){throw 'KSP not running'}
$out=Join-Path $root ('记录\KSP_memory_'+$GameId+'.csv')
for($index=0;$index -lt $Samples;$index++){
  $g=Get-Process -Id $GameId -ErrorAction SilentlyContinue
  if(!$g -or $g.ProcessName -ne 'KSP_x64'){break}
  $os=Get-CimInstance -ClassName Win32_OperatingSystem
  $gpu=& nvidia-smi.exe --id=0 --query-gpu=memory.total,memory.used,memory.free --format=csv,noheader,nounits
  $gpu=$gpu.Split(',')
  $child=0L;$worker=0L
  foreach($p in (Get-CimInstance Win32_Process -Filter "ParentProcessId = $GameId")){
    $child+=$p.WorkingSetSize
    if($p.Name -eq 'python.exe'){
      $worker+=$p.WorkingSetSize
      foreach($c in (Get-CimInstance Win32_Process -Filter "ParentProcessId = $($p.ProcessId) AND Name = 'python.exe'")){
        $child+=$c.WorkingSetSize;$worker+=$c.WorkingSetSize
      }
    }
  }
  [pscustomobject]@{time=(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); KSP_RAM_MiB=[math]::Round($g.WorkingSet64/1MB);Peak_RAM_MiB=[math]::Round($g.PeakWorkingSet64/1MB);private_MiB=[math]::Round($g.PrivateMemorySize64/1MB); host_free_MiB=[math]::Round($os.FreePhysicalMemory/1024);commit_free_MiB=[math]::Round($os.FreeVirtualMemory/1024);GPU0_total_MiB=[int]$gpu[0];GPU0_used_MiB=[int]$gpu[1];GPU0_free_MiB=[int]$gpu[2];host_total_MiB=[math]::Round($os.TotalVisibleMemorySize/1024);children_MiB=[math]::Round($child/1MB);controller_MiB=[math]::Round($worker/1MB);cpu_seconds=[math]::Round($g.CPU,3)} | Export-Csv -LiteralPath $out -NoTypeInformation -Encoding UTF8 -Append
  Start-Sleep -Seconds 3
}
Import-Csv -LiteralPath $out|Select-Object -Last 1|Format-List
