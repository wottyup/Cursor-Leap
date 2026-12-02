$ErrorActionPreference = 'Stop'
$projectDir = $PSScriptRoot
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCommand) { throw 'Cannot find Python. Install the dependencies in tools/requirements-icons.txt.' }
$python = $pythonCommand.Source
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
$output = Join-Path $projectDir 'dist/wotty-Cursor-Leap-lite-v0.6.2'
$work = Join-Path $projectDir 'build/lite-v0.6.2'
if (Test-Path -LiteralPath $output) { throw "Release directory already exists: $output. Preserve it and use a new version for the next build." }
$appOutput = Join-Path $output 'app'
New-Item -ItemType Directory -Path $work -Force | Out-Null
& $dotnet publish (Join-Path $projectDir 'desktop/CursorLeap.Desktop.csproj') -c Release -p:DebugType=None "-p:CursorLeapPython=$python" -o $appOutput
if ($LASTEXITCODE -ne 0) { throw 'WPF publish failed.' }
$adbBinary = $adb + ';.'
$adbApi = (Join-Path $adbDir 'AdbWinApi.dll') + ';.'
$adbUsb = (Join-Path $adbDir 'AdbWinUsbApi.dll') + ';.'
$scrcpy = (Join-Path $projectDir 'scrcpy-server-5.0.1.apk') + ';.'
$ErrorActionPreference = 'Continue'
& $python -m PyInstaller --noconfirm --onedir --console --name CursorLeapEngine --exclude-module numpy --exclude-module PIL.AvifImagePlugin --exclude-module PIL.WebPImagePlugin --exclude-module PIL.ImageCms --exclude-module PIL.ImageTk --exclude-module PIL._imagingmath --add-binary $adbBinary --add-binary $adbApi --add-binary $adbUsb --add-data $scrcpy --distpath $appOutput --workpath (Join-Path $work 'work') --specpath (Join-Path $work 'spec') (Join-Path $projectDir 'windows.py')
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw 'Control engine build failed.' }
$gcc = Get-Command gcc -ErrorAction SilentlyContinue
$windres = Get-Command windres -ErrorAction SilentlyContinue
if (-not $gcc -or -not $windres) { throw 'MinGW gcc and windres are required to build the launcher.' }
$resource = Join-Path $work 'launcher-res.o'
& $windres -I $projectDir -i (Join-Path $projectDir 'launcher/launcher.rc') -o $resource
if ($LASTEXITCODE -ne 0) { throw 'Launcher icon build failed.' }
& $gcc -municode -mwindows -finput-charset=UTF-8 -static -Os (Join-Path $projectDir 'launcher/launcher.c') $resource -o (Join-Path $output 'wotty-Cursor-Leap.exe') -ladvapi32 -lshell32 -luser32
if ($LASTEXITCODE -ne 0) { throw 'Launcher build failed.' }
$scriptText = [System.IO.File]::ReadAllText((Join-Path $projectDir 'launcher/install-runtime.ps1'), [System.Text.Encoding]::UTF8)
[System.IO.File]::WriteAllText((Join-Path $output 'install-runtime.ps1'), $scriptText, [System.Text.UTF8Encoding]::new($true))
Write-Output "Release directory: $output"
