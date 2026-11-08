using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Management;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace CursorLeap.Desktop;

public partial class MainWindow : Window
{
    private Process? _engine;
    private readonly object _writeLock = new();
    private readonly JavaScriptSerializer _json = new JavaScriptSerializer();
    private bool _engineReady;
    private bool _hotkeysLoaded;
    private bool _closing;
    private bool _exitRequested;
    private bool _trayHintShown;
    private System.Windows.Forms.NotifyIcon? _trayIcon;
    private System.Drawing.Icon? _trayImage;
    private readonly DispatcherTimer _speedTimer;
    private ComboBox? _diagramChanged;

    public MainWindow()
    {
        InitializeComponent();
        PcEdge.SelectedIndex = 1;
        PhoneEdge.SelectedIndex = 0;
        _speedTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(120) };
        _speedTimer.Tick += (_, _) => { _speedTimer.Stop(); Send(new { command = "speed", value = SpeedSlider.Value }); };
        UpdateDirectionDiagram();
        DisconnectButton.IsEnabled = false;
        InitializeTray();
        Application.Current.SessionEnding += (_, _) => _exitRequested = true;
        Closing += (_, e) =>
        {
            if (!_exitRequested)
            {
                e.Cancel = true;
                Hide();
                if (!_trayHintShown && _trayIcon != null)
                {
                    _trayHintShown = true;
                    _trayIcon.ShowBalloonTip(3000, "键鼠跨屏仍在运行", "双击托盘图标显示窗口；右键选择“退出”可关闭程序。", System.Windows.Forms.ToolTipIcon.Info);
                }
                return;
            }
            _closing = true;
            _speedTimer.Stop();
            StopEngine();
        };
        Closed += (_, _) =>
        {
            if (_trayIcon != null) { _trayIcon.Visible = false; _trayIcon.ContextMenuStrip?.Dispose(); _trayIcon.Dispose(); }
            _trayImage?.Dispose();
        };
        ContentRendered += (_, _) => StartEngine();
    }

    private void InitializeTray()
    {
        var resource = Application.GetResourceStream(new Uri("pack://application:,,,/wotty-Cursor-Leap;component/Assets/phone-bridge.ico"));
        if (resource == null) throw new InvalidOperationException("缺少托盘图标资源");
        using (resource.Stream)
        using (var icon = new System.Drawing.Icon(resource.Stream))
            _trayImage = (System.Drawing.Icon)icon.Clone();
        var menu = new System.Windows.Forms.ContextMenuStrip();
        menu.Items.Add("显示窗口", null, (_, _) => Dispatcher.BeginInvoke(new Action(RestoreFromTray)));
        menu.Items.Add(new System.Windows.Forms.ToolStripSeparator());
        menu.Items.Add("退出", null, (_, _) => Dispatcher.BeginInvoke(new Action(ExitApplication)));
        _trayIcon = new System.Windows.Forms.NotifyIcon { Icon = _trayImage, Text = "键鼠跨屏", ContextMenuStrip = menu, Visible = true };
        _trayIcon.DoubleClick += (_, _) => Dispatcher.BeginInvoke(new Action(RestoreFromTray));
    }

    private void RestoreFromTray()
    {
        Show();
        if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal;
        Activate();
    }

    private void ExitApplication()
    {
        _exitRequested = true;
        Close();
    }

    private void StartEngine()
    {
        if (_engine != null || _closing) return;
        var path = System.IO.Path.Combine(AppContext.BaseDirectory, "CursorLeapEngine", "CursorLeapEngine.exe");
        if (!System.IO.File.Exists(path))
        {
            StatusText.Text = "缺少控制服务 CursorLeapEngine.exe";
            return;
        }
        try
        {
            _engine = new Process
            {
                StartInfo = new ProcessStartInfo(path, "--bridge")
                {
                    WorkingDirectory = AppContext.BaseDirectory,
                    RedirectStandardInput = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    UseShellExecute = false,
                    CreateNoWindow = true
                },
                EnableRaisingEvents = true
            };
            _engine.OutputDataReceived += (_, e) =>
            {
                if (e.Data is null || _closing) return;
                Dispatcher.BeginInvoke(() => Receive(e.Data));
            };
            _engine.ErrorDataReceived += (_, e) =>
            {
                if (!string.IsNullOrWhiteSpace(e.Data) && !_closing) Dispatcher.BeginInvoke(() => StatusText.Text = e.Data);
            };
            _engine.Exited += (_, _) =>
            {
                if (_closing) return;
                Dispatcher.BeginInvoke(() =>
                {
                    _engineReady = false;
                    _hotkeysLoaded = false;
                    SaveHotkeysButton.IsEnabled = false;
                    ResetHotkeysButton.IsEnabled = false;
                    if (IsLoaded) StatusText.Text = "控制服务已退出，请重新打开程序";
                });
            };
            _engine.Start();
            _engine.BeginOutputReadLine();
            _engine.BeginErrorReadLine();
        }
        catch (Exception ex) { StatusText.Text = "启动控制服务失败：" + ex.Message; }
    }

    private void StopEngine()
    {
        try
        {
            Send(new { command = "close" });
            if (_engine is { HasExited: false } && !_engine.WaitForExit(300)) KillProcessTree(_engine.Id);
        }
        catch (InvalidOperationException) { }
        catch (System.IO.IOException) { }
        catch (System.ComponentModel.Win32Exception) { }
        finally { _engine?.Dispose(); _engine = null; }
    }

    private static void KillProcessTree(int processId)
    {
        try
        {
            using var searcher = new ManagementObjectSearcher("SELECT ProcessId FROM Win32_Process WHERE ParentProcessId=" + processId);
            foreach (ManagementObject child in searcher.Get())
                using (child) KillProcessTree(Convert.ToInt32(child["ProcessId"]));
        }
        catch (ManagementException) { }
        try { using var process = Process.GetProcessById(processId); process.Kill(); }
        catch (ArgumentException) { }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
    }

    private void Send(object message)
    {
        lock (_writeLock)
        {
            try
            {
                if (_engine is { HasExited: false })
                {
                    var json = _json.Serialize(message);
                    var bytes = Encoding.UTF8.GetBytes(json + Environment.NewLine);
                    _engine.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                    _engine.StandardInput.BaseStream.Flush();
                }
            }
            catch (InvalidOperationException) { StatusText.Text = "控制服务未运行"; }
            catch (System.IO.IOException) { StatusText.Text = "控制服务连接已中断"; }
        }
    }

    private void Receive(string line)
    {
        try
        {
            var data = _json.DeserializeObject(line) as Dictionary<string, object>;
            if (data == null || !data.TryGetValue("type", out var kind)) return;
            switch (kind?.ToString())
            {
                case "ready":
                    _engineReady = true;
                    StatusText.Text = "控制服务已就绪，正在查找设备…";
                    PushSettings();
                    Send(new { command = "get_hotkeys" });
                    Send(new { command = "refresh" });
                    break;
                case "status":
                    if (data.TryGetValue("text", out var text)) StatusText.Text = text?.ToString() ?? "";
                    break;
                case "devices":
                    var devices = ((object[])data["devices"]).Select(x => x?.ToString() ?? "").ToArray();
                    var selected = data.TryGetValue("selected", out var chosen) ? chosen?.ToString() ?? "" : "";
                    DeviceList.ItemsSource = devices;
                    DeviceList.SelectedItem = devices.Contains(selected) ? selected : devices.FirstOrDefault();
                    break;
                case "connection":
                    var connected = Convert.ToBoolean(data["connected"]);
                    ConnectButton.IsEnabled = !connected;
                    DisconnectButton.IsEnabled = connected;
                    break;
                case "hotkeys":
                    ShowHotkeys(data);
                    break;
                case "hotkey_error":
                    HotkeyFeedback.Text = data.TryGetValue("message", out var error) ? error?.ToString() ?? "快捷键保存失败" : "快捷键保存失败";
                    break;
                case "screenshot":
                    if (data.TryGetValue("path", out var path) && path is string file)
                    {
                        try
                        {
                            var bitmap = new System.Windows.Media.Imaging.BitmapImage();
                            bitmap.BeginInit();
                            bitmap.CacheOption = System.Windows.Media.Imaging.BitmapCacheOption.OnLoad;
                            bitmap.UriSource = new Uri(file, UriKind.Absolute);
                            bitmap.EndInit();
                            Clipboard.SetImage(bitmap);
                            StatusText.Text = "截图已复制到电脑剪贴板";
                            System.IO.File.Delete(file);
                        }
                        catch (Exception ex) { StatusText.Text = "截图读取失败：" + ex.Message; }
                    }
                    break;
                case "state":
                    if (data.TryGetValue("pc_edge", out var pcEdge)) SelectEdge(PcEdge, pcEdge?.ToString());
                    if (data.TryGetValue("phone_edge", out var phoneEdge)) SelectEdge(PhoneEdge, phoneEdge?.ToString());
                    if (data.TryGetValue("speed", out var speed)) SpeedSlider.Value = Convert.ToDouble(speed);
                    if (data.TryGetValue("image_navigation", out var navigation)) ImageNavigation.IsChecked = Convert.ToBoolean(navigation);
                    break;
            }
        }
        catch (ArgumentException) { StatusText.Text = "控制服务消息格式错误"; }
        catch (InvalidOperationException) { StatusText.Text = "控制服务消息格式错误"; }
        catch (InvalidCastException) { StatusText.Text = "控制服务消息格式错误"; }
        catch (KeyNotFoundException) { StatusText.Text = "控制服务消息格式错误"; }
        catch (FormatException) { StatusText.Text = "控制服务消息格式错误"; }
    }

    private void ShowHotkeys(Dictionary<string, object> data)
    {
        var keys = (object[])data["keys"];
        var modifiers = (object[])data["modifiers"];
        PopulateHotkeyOptions(PhoneHotkeyKey, keys);
        PopulateHotkeyOptions(PcHotkeyKey, keys);
        PopulateHotkeyOptions(PhoneHotkeyModifiers, modifiers);
        PopulateHotkeyOptions(PcHotkeyModifiers, modifiers);
        var phone = (Dictionary<string, object>)data["phone"];
        var pc = (Dictionary<string, object>)data["pc"];
        SelectHotkeyOption(PhoneHotkeyKey, Convert.ToInt32(phone["key"]));
        SelectHotkeyOption(PhoneHotkeyModifiers, Convert.ToInt32(phone["modifiers"]));
        SelectHotkeyOption(PcHotkeyKey, Convert.ToInt32(pc["key"]));
        SelectHotkeyOption(PcHotkeyModifiers, Convert.ToInt32(pc["modifiers"]));
        HotkeyFeedback.Text = _hotkeysLoaded ? "快捷键已保存，立即生效。" : "已读取快捷键。";
        _hotkeysLoaded = true;
        SaveHotkeysButton.IsEnabled = true;
        ResetHotkeysButton.IsEnabled = true;
    }

    private static void PopulateHotkeyOptions(ComboBox box, object[] options)
    {
        box.Items.Clear();
        foreach (Dictionary<string, object> option in options)
            box.Items.Add(new ComboBoxItem { Content = option["label"]?.ToString(), Tag = Convert.ToInt32(option["value"]) });
    }

    private static void SelectHotkeyOption(ComboBox box, int value)
    {
        foreach (ComboBoxItem item in box.Items)
            if (item.Tag is int tag && tag == value) { box.SelectedItem = item; return; }
        throw new ArgumentException("未找到快捷键选项");
    }

    private static int HotkeyOption(ComboBox box) =>
        box.SelectedItem is ComboBoxItem item && item.Tag is int value ? value : throw new ArgumentException("请选择快捷键");

    private void SaveHotkeys(object sender, RoutedEventArgs e)
    {
        if (!_engineReady || !_hotkeysLoaded) { HotkeyFeedback.Text = "控制服务尚未就绪"; return; }
        try
        {
            var phone = new { key = HotkeyOption(PhoneHotkeyKey), modifiers = HotkeyOption(PhoneHotkeyModifiers) };
            var pc = new { key = HotkeyOption(PcHotkeyKey), modifiers = HotkeyOption(PcHotkeyModifiers) };
            HotkeyFeedback.Text = "正在保存…";
            Send(new { command = "set_hotkeys", phone, pc });
        }
        catch (ArgumentException error) { HotkeyFeedback.Text = error.Message; }
    }

    private void ResetHotkeys(object sender, RoutedEventArgs e)
    {
        if (!_engineReady || !_hotkeysLoaded) { HotkeyFeedback.Text = "控制服务尚未就绪"; return; }
        HotkeyFeedback.Text = "正在恢复默认…";
        Send(new { command = "reset_hotkeys" });
    }

    private void PushSettings()
    {
        Send(new { command = "clone_bridge", enabled = CloneBridge.IsChecked == true });
        Send(new { command = "pc_edge", value = SelectedEdge(PcEdge) });
        Send(new { command = "phone_edge", value = SelectedEdge(PhoneEdge) });
        Send(new { command = "speed", value = SpeedSlider.Value });
        Send(new { command = "image_navigation", enabled = ImageNavigation.IsChecked == true });
    }

    private static string SelectedEdge(ComboBox box) =>
        (box.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "right";

    private static void SelectEdge(ComboBox box, string? edge)
    {
        foreach (ComboBoxItem item in box.Items)
            if (item.Tag?.ToString() == edge) { box.SelectedItem = item; return; }
    }

    private static string ChineseEdge(string edge) => edge switch
    {
        "left" => "左", "right" => "右", "top" => "上", _ => "下"
    };

    private void UpdateDirectionDiagram()
    {
        if (DirectionLine is null || ExitIndicator is null || DirectionArrow is null || ReturnLine is null || ReturnIndicator is null || ReturnArrow is null || DirectionCaption is null) return;
        var pc = SelectedEdge(PcEdge);
        var phone = SelectedEdge(PhoneEdge);
        var computerX = Canvas.GetLeft(ComputerModel);
        var computerY = Canvas.GetTop(ComputerModel);
        var phoneX = Canvas.GetLeft(PhoneModel);
        var phoneY = Canvas.GetTop(PhoneModel);
        if (double.IsNaN(computerX)) { computerX = 55; computerY = 52; phoneX = 195; phoneY = 55; }
        if (_diagramChanged == PhoneEdge)
        {
            phoneX = phone switch { "left" => computerX + 118, "right" => computerX - 64, _ => computerX + 27 };
            phoneY = phone switch { "top" => computerY + 98, "bottom" => computerY - 92, _ => computerY + 2 };
        }
        else
        {
            computerX = pc switch { "left" => phoneX + 64, "right" => phoneX - 118, _ => phoneX - 27 };
            computerY = pc switch { "top" => phoneY + 92, "bottom" => phoneY - 98, _ => phoneY - 2 };
        }
        var shiftX = Math.Max(0, -Math.Min(computerX, phoneX));
        shiftX -= Math.Max(0, Math.Max(computerX + 96 + shiftX, phoneX + 42 + shiftX) - 294);
        var shiftY = Math.Max(0, -Math.Min(computerY, phoneY));
        shiftY -= Math.Max(0, Math.Max(computerY + 88 + shiftY, phoneY + 82 + shiftY) - 190);
        computerX += shiftX; phoneX += shiftX; computerY += shiftY; phoneY += shiftY;
        Canvas.SetLeft(ComputerModel, computerX);
        Canvas.SetTop(ComputerModel, computerY);
        Canvas.SetLeft(PhoneModel, phoneX);
        Canvas.SetTop(PhoneModel, phoneY);
        var (startX, startY) = pc switch
        {
            "left" => (computerX, computerY + 33),
            "top" => (computerX + 48, computerY),
            "bottom" => (computerX + 48, computerY + 66),
            _ => (computerX + 96, computerY + 33)
        };
        var visualStartX = startX;
        var visualStartY = startY;
        var (entryX, entryY) = phone switch
        {
            "left" => (phoneX, phoneY + 41),
            "right" => (phoneX + 42, phoneY + 41),
            "top" => (phoneX + 21, phoneY),
            _ => (phoneX + 21, phoneY + 82)
        };
        DirectionLine.X1 = visualStartX; DirectionLine.Y1 = visualStartY;
        DirectionLine.X2 = entryX; DirectionLine.Y2 = entryY;
        ExitIndicator.X1 = startX - (pc is "top" or "bottom" ? 8 : 0);
        ExitIndicator.Y1 = startY - (pc is "left" or "right" ? 8 : 0);
        ExitIndicator.X2 = startX + (pc is "top" or "bottom" ? 8 : 0);
        ExitIndicator.Y2 = startY + (pc is "left" or "right" ? 8 : 0);
        DirectionArrow.Text = pc switch { "left" => "←", "top" => "↑", "bottom" => "↓", _ => "→" };
        Canvas.SetLeft(DirectionArrow, entryX - 15);
        Canvas.SetTop(DirectionArrow, entryY - 24);
        ReturnLine.X1 = entryX; ReturnLine.Y1 = entryY + 11;
        ReturnLine.X2 = visualStartX; ReturnLine.Y2 = visualStartY + 11;
        ReturnIndicator.X1 = entryX - (phone is "top" or "bottom" ? 8 : 0);
        ReturnIndicator.Y1 = entryY + (phone is "left" or "right" ? 4 : 11);
        ReturnIndicator.X2 = entryX + (phone is "top" or "bottom" ? 8 : 0);
        ReturnIndicator.Y2 = entryY + (phone is "left" or "right" ? 18 : 11);
        ReturnArrow.Text = phone switch { "left" => "←", "right" => "→", "top" => "↑", _ => "↓" };
        Canvas.SetLeft(ReturnArrow, startX - 3);
        Canvas.SetTop(ReturnArrow, startY - 9);
        Canvas.SetLeft(ExitPoint, startX - 3);
        Canvas.SetTop(ExitPoint, startY - 3);
        Canvas.SetLeft(ReturnPoint, entryX - 3);
        Canvas.SetTop(ReturnPoint, entryY - 3);
        DirectionCaption.Text = $"电脑{ChineseEdge(pc)}出 · 手机{ChineseEdge(phone)}返";
    }

    private void RefreshDevices(object sender, RoutedEventArgs e) => Send(new { command = "refresh" });
    private void DeviceChanged(object sender, SelectionChangedEventArgs e)
    {
        if (DeviceList.SelectedItem is string serial) Send(new { command = "select_device", serial });
    }
    private void ConnectWifi(object sender, RoutedEventArgs e) => Send(new { command = "connect_wifi", address = WifiAddress.Text.Trim() });
    private void PairWifi(object sender, RoutedEventArgs e)
    {
        Send(new { command = "pair_wifi", address = PairAddress.Text.Trim(), code = PairCode.Password.Trim() });
        PairCode.Clear();
    }
    private void Connect(object sender, RoutedEventArgs e)
    {
        if (!_engineReady) { StatusText.Text = "控制服务尚未就绪"; return; }
        Send(new { command = "select_device", serial = DeviceList.SelectedItem?.ToString() ?? "" });
        PushSettings();
        Send(new { command = "connect" });
    }
    private void Disconnect(object sender, RoutedEventArgs e) => Send(new { command = "disconnect" });
    private void CopyToPhone(object sender, RoutedEventArgs e) => Send(new { command = "copy_to_phone" });
    private void EdgeChanged(object sender, SelectionChangedEventArgs e)
    {
        _diagramChanged = sender as ComboBox;
        UpdateDirectionDiagram();
        if (PcEdge is null || PhoneEdge is null) return;
        Send(new { command = "pc_edge", value = SelectedEdge(PcEdge) });
        Send(new { command = "phone_edge", value = SelectedEdge(PhoneEdge) });
    }
    private void SpeedChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (SpeedValue is null) return;
        SpeedValue.Text = $"{SpeedSlider.Value:F1}×";
        _speedTimer?.Stop();
        _speedTimer?.Start();
    }
    private void NavigationChanged(object sender, RoutedEventArgs e)
    {
        if (ImageNavigation is not null) Send(new { command = "image_navigation", enabled = ImageNavigation.IsChecked == true });
    }
}
