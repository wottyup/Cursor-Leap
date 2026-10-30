$ErrorActionPreference = 'Stop'
$projectDir = $PSScriptRoot
$dotnetCommand = Get-Command dotnet -ErrorAction SilentlyContinue
$dotnet = if ($dotnetCommand) { $dotnetCommand.Source } else { Join-Path $env:ProgramFiles 'dotnet/dotnet.exe' }
if (-not (Test-Path -LiteralPath $dotnet)) { throw 'Cannot find the .NET SDK.' }
$adbCommand = Get-Command adb -ErrorAction SilentlyContinue
$adb = if ($adbCommand) { $adbCommand.Source } else { 'D:/adb/adb.exe' }
if (-not (Test-Path -LiteralPath $adb)) { throw 'Cannot find adb.exe. Add Android platform-tools to PATH.' }
$adbDir = Split-Path -Parent $adb
foreach ($file in @('AdbWinApi.dll', 'AdbWinUsbApi.dll')) {
    if (-not (Test-Path -LiteralPath (Join-Path $adbDir $file))) { throw "ADB directory is missing $file." }
}
$output = Join-Path $projectDir 'dist/wotty-Cursor-Leap-compact-v52'
$work = Join-Path $projectDir 'build/compact-v52'
New-Item -ItemType Directory -Path $work -Force | Out-Null
& $dotnet publish (Join-Path $projectDir 'desktop/CursorLeap.Desktop.csproj') -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=None -o $output
if ($LASTEXITCODE -ne 0) { throw 'WPF publish failed.' }
$adbBinary = $adb + ';.'
$adbApi = (Join-Path $adbDir 'AdbWinApi.dll') + ';.'
$adbUsb = (Join-Path $adbDir 'AdbWinUsbApi.dll') + ';.'
$scrcpy = (Join-Path $projectDir 'scrcpy-server-5.0.1.apk') + ';.'
$ErrorActionPreference = 'Continue'
& python -m PyInstaller --noconfirm --onefile --console --name CursorLeapEngine --exclude-module numpy --exclude-module PIL.AvifImagePlugin --exclude-module PIL.WebPImagePlugin --exclude-module PIL.ImageCms --exclude-module PIL.ImageTk --exclude-module PIL._imagingmath --add-binary $adbBinary --add-binary $adbApi --add-binary $adbUsb --add-data $scrcpy --distpath $output --workpath (Join-Path $work 'work') --specpath (Join-Path $work 'spec') (Join-Path $projectDir 'windows.py')
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw 'Control engine build failed.' }
Write-Output "Release directory: $output"
