$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$installer = Join-Path ([System.IO.Path]::GetTempPath()) ('CursorLeap-NET48-' + [Guid]::NewGuid().ToString('N') + '.exe')
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $progress = New-Object System.Windows.Forms.Form
    $progress.Text = '键鼠跨屏 - 下载运行库'
    $progress.StartPosition = 'CenterScreen'
    $progress.Size = New-Object System.Drawing.Size(420, 125)
    $progress.FormBorderStyle = 'FixedDialog'; $progress.MaximizeBox = $false; $progress.ControlBox = $false
    $label = New-Object System.Windows.Forms.Label
    $label.AutoSize = $true; $label.Location = New-Object System.Drawing.Point(18, 18)
    $label.Text = '正在从微软下载 .NET Framework 4.8，请稍候…'
    $progress.Controls.Add($label)
    $progress.Show(); $progress.Refresh()
    $client = New-Object System.Net.WebClient
    try { $client.DownloadFile('https://go.microsoft.com/fwlink/?linkid=2088631', $installer) } finally { $client.Dispose(); $progress.Close(); $progress.Dispose() }
    $signature = Get-AuthenticodeSignature -LiteralPath $installer
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation') { throw '下载文件的微软数字签名验证失败。' }
    $process = Start-Process -FilePath $installer -ArgumentList '/passive', '/norestart' -Verb RunAs -PassThru -Wait
    if ($process.ExitCode -eq 3010 -or $process.ExitCode -eq 1641) {
        [System.Windows.Forms.MessageBox]::Show('运行库安装完成，请重新启动电脑后打开键鼠跨屏。','键鼠跨屏') | Out-Null
        exit 1
    }
    if ($process.ExitCode -ne 0) { throw ('安装未完成，错误代码：' + $process.ExitCode) }
    exit 0
} catch {
    [System.Windows.Forms.MessageBox]::Show(('无法安装运行库：' + $_.Exception.Message + '。请检查网络，或从微软官网手动安装 .NET Framework 4.8。'),'键鼠跨屏') | Out-Null
    exit 1
} finally { Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue }
