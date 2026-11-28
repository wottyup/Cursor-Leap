using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Management;
using System.Runtime.InteropServices;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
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
    private bool? _edgeSwitchEnabled;
    private bool? _pendingEdgeSwitch;
    private bool? _scrollCompatibility;
    private bool _scrollPending;
    private bool _connected;
    private string? _captureTarget;
    private bool _captureReady;
    private bool _captureSaving;
    private int _captureToken;
    private int _phoneKey, _phoneModifiers, _pcKey, _pcModifiers;
    private string _phoneLabel = "正在读取…", _pcLabel = "正在读取…";
    private readonly HashSet<int> _availableHotkeyKeys = new();
    private bool _closing;
    private bool _exitRequested;
    private bool _trayHintShown;
    private static readonly Brush EdgeBlue = new SolidColorBrush(Color.FromRgb(8, 120, 248));
    private static readonly Brush EdgeGold = new SolidColorBrush(Color.FromRgb(213, 142, 24));
    private static readonly Brush EdgeGray = new SolidColorBrush(Color.FromRgb(168, 184, 203));
    private static readonly Brush PhoneActive = new SolidColorBrush(Color.FromRgb(231, 242, 255));
    private static readonly Brush PhoneInactive = new SolidColorBrush(Color.FromRgb(241, 244, 247));
    private static readonly Brush CaptionActive = new SolidColorBrush(Color.FromRgb(103, 120, 141));
    private System.Windows.Forms.NotifyIcon? _trayIcon;
    private System.Drawing.Icon? _trayImage;
    private readonly DispatcherTimer _speedTimer;
    private readonly DispatcherTimer _modeTimer;
    private readonly DispatcherTimer _scrollTimer;
    private ComboBox? _diagramChanged;

    public MainWindow()
    {
        InitializeComponent();
        PcEdge.SelectedIndex = 1;
        PhoneEdge.SelectedIndex = 0;
        _speedTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(120) };
        _speedTimer.Tick += (_, _) => { _speedTimer.Stop(); Send(new { command = "speed", value = SpeedSlider.Value }); };
        _modeTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(3) };
        _modeTimer.Tick += (_, _) => ModeSyncTimedOut();
        _scrollTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(3) };
        _scrollTimer.Tick += (_, _) => ScrollSyncTimedOut();
        UpdateDirectionDiagram();
        RenderSwitchMode();
        DisconnectButton.IsEnabled = false;
        InitializeTray();
        SourceInitialized += (_, _) => HwndSource.FromHwnd(new WindowInteropHelper(this).Handle)?.AddHook(HotkeyWindowProc);
        Deactivated += (_, _) => { if (_captureTarget != null) { EndHotkeyCapture(); HotkeyFeedback.Text = "快捷键录入已取消。"; } };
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
            _modeTimer.Stop();
            _scrollTimer.Stop();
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
            SetEngineUnavailable();
            StatusText.Text = "缺少控制服务 CursorLeapEngine.exe";
            HotkeyFeedback.Text = "控制服务未启动，无法设置快捷键。";
            PhoneHotkeyButton.Content = "控制服务不可用"; PcHotkeyButton.Content = "控制服务不可用";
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
                    SetEngineUnavailable();
                    _hotkeysLoaded = false;
                    _captureTarget = null; _captureReady = false; _captureSaving = false;
                    PhoneHotkeyButton.IsEnabled = false; PhoneHotkeyButton.Content = "控制服务未运行";
                    PcHotkeyButton.IsEnabled = false; PcHotkeyButton.Content = "控制服务未运行";
                    ResetHotkeysButton.IsEnabled = false;
                    if (IsLoaded) StatusText.Text = "控制服务已退出，请重新打开程序";
                });
            };
            _engine.Start();
            _engine.BeginOutputReadLine();
            _engine.BeginErrorReadLine();
        }
        catch (Exception ex)
        {
            SetEngineUnavailable();
            StatusText.Text = "启动控制服务失败：" + ex.Message;
            HotkeyFeedback.Text = "控制服务未启动，无法设置快捷键。";
            PhoneHotkeyButton.Content = "控制服务不可用"; PcHotkeyButton.Content = "控制服务不可用";
        }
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

    private void Send(object message) => TrySend(message);

    private bool TrySend(object message)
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
                    return true;
                }
            }
            catch (InvalidOperationException) { StatusText.Text = "控制服务未运行"; }
            catch (System.IO.IOException) { StatusText.Text = "控制服务连接已中断"; }
        }
        return false;
    }

    private void Receive(string line)
    {
        try
        {
            var data = _json.DeserializeObject(line) as Dictionary<string, object>;
            if (data == null || !data.TryGetValue("type", out var kind)) return;
            if (!_engineReady && kind?.ToString() != "ready") return;
            switch (kind?.ToString())
            {
                case "ready":
                    var expectedVersion = typeof(App).Assembly.GetName().Version?.ToString(3);
                    if (!data.TryGetValue("version", out var engineVersion) || engineVersion?.ToString() != expectedVersion ||
                        !data.TryGetValue("edge_switch", out var initialMode) || initialMode is not bool ||
                        !data.TryGetValue("scroll_compatibility", out var initialScroll) || initialScroll is not bool)
                    {
                        SetEngineUnavailable();
                        StatusText.Text = "界面与控制服务版本不一致。请从系统托盘退出旧版，将新版完整解压到新文件夹后启动。";
                        SwitchModeStatus.Text = "控制服务版本不一致，无法确认切屏模式。";
                        break;
                    }
                    _engineReady = true;
                    SetEdgeSwitch((bool)initialMode);
                    SetScrollCompatibility((bool)initialScroll);
                    StatusText.Text = "控制服务已就绪，正在查找设备…";
                    PushSettings();
                    Send(new { command = "get_state" });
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
                    _connected = Convert.ToBoolean(data["connected"]);
                    UpdateConnectionControls();
                    break;
                case "hotkeys":
                    ShowHotkeys(data);
                    break;
                case "hotkey_error":
                    _captureSaving = false;
                    HotkeyFeedback.Text = data.TryGetValue("message", out var error) ? error?.ToString() ?? "快捷键保存失败" : "快捷键保存失败";
                    RenderHotkeyButtons();
                    break;
                case "hotkey_capture":
                    ReceiveHotkeyCapture(data);
                    break;
                case "hotkey_capture_cancelled":
                    if (_captureTarget != null) { EndHotkeyCapture(); HotkeyFeedback.Text = "已切换模式，快捷键录入已取消。"; }
                    break;
                case "edge_switch":
                    SetEdgeSwitch(Convert.ToBoolean(data["enabled"]));
                    if (data.TryGetValue("error", out var edgeError) && edgeError != null) StatusText.Text = edgeError.ToString();
                    break;
                case "scroll_compatibility":
                    SetScrollCompatibility(Convert.ToBoolean(data["enabled"]));
                    if (data.TryGetValue("error", out var scrollError) && scrollError != null) ScrollStatus.Text = scrollError.ToString();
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
                    // Confirm the mode before applying other settings, whose UI events may send messages.
                    if (data.TryGetValue("edge_switch", out var edgeSwitch)) SetEdgeSwitch(Convert.ToBoolean(edgeSwitch));
                    if (data.TryGetValue("scroll_compatibility", out var scrollCompatibility)) SetScrollCompatibility(Convert.ToBoolean(scrollCompatibility));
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
        _availableHotkeyKeys.Clear();
        foreach (Dictionary<string, object> key in (IEnumerable)data["keys"])
            _availableHotkeyKeys.Add(Convert.ToInt32(key["value"]));
        var phone = (Dictionary<string, object>)data["phone"];
        var pc = (Dictionary<string, object>)data["pc"];
        _phoneKey = Convert.ToInt32(phone["key"]); _phoneModifiers = Convert.ToInt32(phone["modifiers"]);
        _pcKey = Convert.ToInt32(pc["key"]); _pcModifiers = Convert.ToInt32(pc["modifiers"]);
        _phoneLabel = data["phone_label"]?.ToString() ?? "快捷键不可用";
        _pcLabel = data["pc_label"]?.ToString() ?? "快捷键不可用";
        var saved = _hotkeysLoaded;
        _hotkeysLoaded = true;
        if (_captureSaving) EndHotkeyCapture();
        RenderHotkeyButtons();
        PhoneHotkeyButton.IsEnabled = true;
        PcHotkeyButton.IsEnabled = true;
        ResetHotkeysButton.IsEnabled = true;
        HotkeyFeedback.Text = saved ? "快捷键已保存，立即生效。" : "点击快捷键后按下新组合。";
    }

    private void RenderHotkeyButtons()
    {
        var prompt = _captureSaving ? "正在保存…" : _captureReady ? "请按下组合键…" : "准备录入…";
        PhoneHotkeyButton.Content = _captureTarget == "phone" ? prompt : _phoneLabel;
        PcHotkeyButton.Content = _captureTarget == "pc" ? prompt : _pcLabel;
    }

    private void RecordPhoneHotkey(object sender, RoutedEventArgs e) => BeginHotkeyCapture("phone");
    private void RecordPcHotkey(object sender, RoutedEventArgs e) => BeginHotkeyCapture("pc");

    private void BeginHotkeyCapture(string target)
    {
        if (!_engineReady || !_hotkeysLoaded) { HotkeyFeedback.Text = "控制服务尚未就绪"; return; }
        if (HotkeySwitch.IsChecked != true) { HotkeyFeedback.Text = "请先启用快捷键切屏"; return; }
        EndHotkeyCapture();
        _captureTarget = target; _captureReady = false; _captureSaving = false;
        int token = ++_captureToken;
        RenderHotkeyButtons();
        HotkeyFeedback.Text = "正在准备录入…";
        Send(new { command = "hotkey_capture", enabled = true, token });
    }

    private void ReceiveHotkeyCapture(Dictionary<string, object> data)
    {
        if (_captureTarget == null || Convert.ToInt32(data["token"]) != _captureToken) return;
        if (!Convert.ToBoolean(data["enabled"]))
        {
            string message = data.TryGetValue("error", out var error) ? error?.ToString() ?? "无法录入快捷键" : "无法录入快捷键";
            EndHotkeyCapture(); HotkeyFeedback.Text = message; return;
        }
        _captureReady = true;
        RenderHotkeyButtons();
        HotkeyFeedback.Text = "请按下新的组合键，按 Esc 取消。";
        if (_captureTarget == "phone") PhoneHotkeyButton.Focus(); else PcHotkeyButton.Focus();
    }

    private void EndHotkeyCapture()
    {
        if (_captureTarget == null) return;
        _captureTarget = null; _captureReady = false; _captureSaving = false;
        int token = ++_captureToken;
        if (_engineReady) Send(new { command = "hotkey_capture", enabled = false, token });
        RenderHotkeyButtons();
    }

    [DllImport("user32.dll")]
    private static extern short GetKeyState(int key);
    private static bool KeyIsDown(int key) => (GetKeyState(key) & 0x8000) != 0;

    private IntPtr HotkeyWindowProc(IntPtr hwnd, int message, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (_captureTarget == null || !_captureReady || message != 0x100 && message != 0x101 && message != 0x104 && message != 0x105)
            return IntPtr.Zero;
        handled = true;
        if (message == 0x101 || message == 0x105 || _captureSaving) return IntPtr.Zero;
        long flags = lParam.ToInt64();
        if ((flags & (1L << 30)) != 0) return IntPtr.Zero;
        int vk = wParam.ToInt32();
        if (vk == 0x1b) { EndHotkeyCapture(); HotkeyFeedback.Text = "快捷键录入已取消。"; return IntPtr.Zero; }
        if (vk == 0x10 || vk == 0x11 || vk == 0x12 || vk >= 0xa0 && vk <= 0xa5) return IntPtr.Zero;
        if (KeyIsDown(0x5b) || KeyIsDown(0x5c) || vk == 0x5b || vk == 0x5c)
        {
            HotkeyFeedback.Text = "不支持 Windows 系统键，请使用 Ctrl、Alt 或 Shift。"; return IntPtr.Zero;
        }
        int key = HotkeyKey.Normalize(vk, (int)((flags >> 16) & 0xff), (flags & (1L << 24)) != 0);
        int modifiers = (KeyIsDown(0x11) ? 1 : 0) | (KeyIsDown(0x12) ? 2 : 0) | (KeyIsDown(0x10) ? 4 : 0);
        if (!_availableHotkeyKeys.Contains(key) || modifiers == 0 && !HotkeyKey.CanUseWithoutModifiers(key))
        {
            HotkeyFeedback.Text = "请按组合键，或单独按 F1～F12 / 小键盘按键。"; return IntPtr.Zero;
        }
        var phone = new { key = _captureTarget == "phone" ? key : _phoneKey,
                          modifiers = _captureTarget == "phone" ? modifiers : _phoneModifiers };
        var pc = new { key = _captureTarget == "pc" ? key : _pcKey,
                       modifiers = _captureTarget == "pc" ? modifiers : _pcModifiers };
        _captureSaving = true; RenderHotkeyButtons();
        HotkeyFeedback.Text = "正在保存…";
        Send(new { command = "set_hotkeys", phone, pc });
        return IntPtr.Zero;
    }

    private void ResetHotkeys(object sender, RoutedEventArgs e)
    {
        if (!_engineReady || !_hotkeysLoaded) { HotkeyFeedback.Text = "控制服务尚未就绪"; return; }
        if (HotkeySwitch.IsChecked != true) { HotkeyFeedback.Text = "请先启用快捷键切屏"; return; }
        EndHotkeyCapture();
        HotkeyFeedback.Text = "正在恢复默认…";
        Send(new { command = "reset_hotkeys" });
    }

    private void PushSettings()
    {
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
    private void SetEdgeSwitch(bool enabled)
    {
        _modeTimer.Stop();
        _edgeSwitchEnabled = enabled;
        _pendingEdgeSwitch = null;
        RenderSwitchMode();
    }
    private void RenderSwitchMode()
    {
        // Only a backend reply may change the confirmed selection.
        EdgeSwitch.IsChecked = _edgeSwitchEnabled == true;
        HotkeySwitch.IsChecked = _edgeSwitchEnabled == false;
        var available = _engineReady && !_pendingEdgeSwitch.HasValue;
        EdgeSwitch.IsEnabled = available; HotkeySwitch.IsEnabled = available;
        SetEdgeControlsEnabled(available && _edgeSwitchEnabled == true);
        SetHotkeyControlsEnabled(available && _edgeSwitchEnabled == false);
        SwitchModeStatus.Text = !_engineReady ? "控制服务尚未就绪，未确认切屏模式。" :
            _pendingEdgeSwitch.HasValue ? "正在切换到" + (_pendingEdgeSwitch.Value ? "边缘" : "快捷键") + "模式…" :
            !_edgeSwitchEnabled.HasValue ? "未确认切屏模式，请选择一种模式。" :
            _edgeSwitchEnabled.Value ? "当前：边缘模式（快捷键切屏已关闭）" : "当前：快捷键模式（两端边缘切屏已关闭）";
        UpdateConnectionControls();
    }
    private void UpdateConnectionControls()
    {
        ConnectButton.IsEnabled = _engineReady && _edgeSwitchEnabled.HasValue && !_pendingEdgeSwitch.HasValue && !_connected;
        DisconnectButton.IsEnabled = _engineReady && _connected;
    }
    private void SetEngineUnavailable()
    {
        _engineReady = false;
        _edgeSwitchEnabled = null; _pendingEdgeSwitch = null;
        _modeTimer.Stop();
        _scrollCompatibility = null; _scrollPending = false;
        _scrollTimer.Stop();
        RenderScrollCompatibility();
        RenderSwitchMode();
    }
    private void ModeSyncTimedOut()
    {
        _modeTimer.Stop();
        _edgeSwitchEnabled = null; _pendingEdgeSwitch = null;
        RenderSwitchMode();
        SwitchModeStatus.Text = "切屏模式未确认，请重新选择。若仍无响应，请从托盘退出后重启。";
        // Query the actual mode without keeping the selectors locked.
        if (_engineReady) Send(new { command = "get_state" });
    }
    private void SetScrollCompatibility(bool enabled)
    {
        _scrollTimer.Stop();
        _scrollCompatibility = enabled; _scrollPending = false;
        RenderScrollCompatibility();
    }
    private void RenderScrollCompatibility()
    {
        ScrollCompatibility.IsChecked = _scrollCompatibility;
        ScrollCompatibility.IsEnabled = _engineReady && !_scrollPending;
        ScrollStatus.Text = !_engineReady ? "控制服务尚未就绪，未确认滚轮设置。" :
            _scrollPending ? "正在保存滚轮设置…" :
            !_scrollCompatibility.HasValue ? "未确认滚轮设置，请重新选择。" :
            _scrollCompatibility.Value ? "已启用：在指针附近模拟上下滑动，设置会自动保存。" :
            "部分页面滚动很慢时开启，例如闲鱼的收藏、浏览历史和关注页面。";
    }
    private void ScrollCompatibilityClicked(object sender, RoutedEventArgs e)
    {
        if (!_engineReady || _scrollPending) { RenderScrollCompatibility(); return; }
        bool enabled = ScrollCompatibility.IsChecked == true;
        _scrollPending = true;
        RenderScrollCompatibility();
        _scrollTimer.Start();
        if (!TrySend(new { command = "scroll_compatibility", enabled })) ScrollSyncTimedOut();
    }
    private void ScrollSyncTimedOut()
    {
        _scrollTimer.Stop();
        _scrollCompatibility = null; _scrollPending = false;
        RenderScrollCompatibility();
        ScrollStatus.Text = "滚轮设置未确认，请重新选择。若仍无响应，请从托盘退出后重启。";
        if (_engineReady) Send(new { command = "get_state" });
    }
    private void SetEdgeControlsEnabled(bool enabled)
    {
        if (!enabled) { PcEdge.IsDropDownOpen = false; PhoneEdge.IsDropDownOpen = false; }
        PcEdge.IsEnabled = enabled; PhoneEdge.IsEnabled = enabled;
        PcEdgeLabel.IsEnabled = enabled; PhoneEdgeLabel.IsEnabled = enabled;
        PcEdgeLabel.Opacity = enabled ? 1 : 0.45; PhoneEdgeLabel.Opacity = enabled ? 1 : 0.45;
        EdgeDiagramContainer.IsEnabled = enabled;
        EdgeDiagramContainer.Opacity = enabled ? 1 : 0.65;
        var entryBrush = enabled ? EdgeBlue : EdgeGray;
        var returnBrush = enabled ? EdgeGold : EdgeGray;
        PhoneModel.BorderBrush = entryBrush; PhoneModel.Background = enabled ? PhoneActive : PhoneInactive;
        DirectionLine.Stroke = entryBrush; ExitIndicator.Stroke = entryBrush;
        DirectionArrow.Foreground = entryBrush; ExitPoint.Fill = entryBrush;
        ReturnLine.Stroke = returnBrush; ReturnIndicator.Stroke = returnBrush;
        ReturnArrow.Foreground = returnBrush; ReturnPoint.Fill = returnBrush;
        DirectionCaption.Foreground = enabled ? CaptionActive : EdgeGray;
    }
    private void SetHotkeyControlsEnabled(bool enabled)
    {
        HotkeySettings.IsEnabled = enabled;
        HotkeySettings.Opacity = enabled ? 1 : 0.55;
    }
    private void SwitchModeClicked(object sender, RoutedEventArgs e)
    {
        if (!_engineReady || _pendingEdgeSwitch.HasValue) { RenderSwitchMode(); return; }
        bool enabled = ReferenceEquals(sender, EdgeSwitch);
        if (_captureTarget != null) { EndHotkeyCapture(); HotkeyFeedback.Text = "已切换模式，快捷键录入已取消。"; }
        // Click also reapplies the selected mode; Checked cannot do that.
        _pendingEdgeSwitch = enabled;
        RenderSwitchMode();
        _modeTimer.Start();
        if (!TrySend(new { command = "edge_switch", enabled })) ModeSyncTimedOut();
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
