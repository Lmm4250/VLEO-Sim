param(
  [Parameter(Mandatory=$true)][string]$Repository,
  [Parameter(Mandatory=$true)][string]$Destination,
  [switch]$ConsoleBuild
)
$ErrorActionPreference='Stop'
$repo=$Repository.Trim() -replace '^https://github\.com/','' -replace '/+$','' -replace '\.git$',''
if ($repo -notmatch '^[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}$' -or $repo.Split('/')[1] -in @('.','..')){
  throw '请填写 GitHub 的“账号/仓库名”，也可以粘贴完整仓库网址。'
}
$target=[IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $target){throw '构建输出文件已经存在，请指定新路径。'}
$dir=[IO.Path]::GetDirectoryName($target)
[void][IO.Directory]::CreateDirectory($dir)
$tmp=Join-Path $dir ('vleo-build-'+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($tmp)
$here=$PSScriptRoot
$oldTemp=$env:TEMP
$oldTmp=$env:TMP
$who=Join-Path $tmp 'repo.txt'
try {
  $env:TEMP=$tmp
  $env:TMP=$tmp
  [IO.File]::WriteAllText($who,$repo,[Text.UTF8Encoding]::new($false))
  $catalog=Join-Path $here 'catalog.tsv.gz'
  $compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
  if (!(Test-Path -LiteralPath $compiler)){throw '.NET Framework 4.8 编译器不可用。'}
  $src=@('Catalog','Disk','Install','Network','Program','Window')|ForEach-Object{Join-Path $here ($_+'.cs')}
  $mode=if($ConsoleBuild){'exe'}else{'winexe'}
  & $compiler /nologo /optimize+ /platform:x64 "/target:$mode" /codepage:65001 /r:System.Core.dll /r:System.IO.Compression.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll "/resource:$catalog,vleo" "/resource:$who,repo" "/out:$target" $src
  if($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $target -PathType Leaf)){throw '生成安装程序失败。'}
  $bytes=[IO.File]::ReadAllBytes($target)
  $assembly=[Reflection.Assembly]::ReflectionOnlyLoad($bytes)
  $s=$assembly.GetManifestResourceStream('repo')
  $reader=[IO.StreamReader]::new($s,[Text.Encoding]::UTF8)
  try{$value=$reader.ReadToEnd()}finally{$reader.Dispose()}
  if($value -cne $repo){throw '仓库地址核对失败。'}
  Write-Host ('已绑定 https://github.com/'+$value+'/releases/download/v13.0.0/')
} finally {
  $env:TEMP=$oldTemp
  $env:TMP=$oldTmp
  if([IO.File]::Exists($who)){[IO.File]::Delete($who)}
  if([IO.Directory]::Exists($tmp) -and [IO.Directory]::GetFileSystemEntries($tmp).Length -eq 0){[IO.Directory]::Delete($tmp,$false)}
}
