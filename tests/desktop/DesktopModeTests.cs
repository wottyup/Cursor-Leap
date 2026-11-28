using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using CursorLeap.Desktop;

// Run on Windows with .NET Framework 4.8. The real window, XAML, click handlers
// and bridge receiver are used; an echo process stands in for a stalled engine.
internal static class DesktopModeTests
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static int _checks;

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "--echo")
        {
            string? line;
            while ((line = Console.ReadLine()) != null)
            {
                Console.WriteLine(line);
                if (line.Contains("\"close\"")) break;
            }
            return 0;
        }

        var app = new App { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        var window = new MainWindow();
        using var engine = Process.Start(new ProcessStartInfo(Assembly.GetExecutingAssembly().Location, "--echo")
        {
            UseShellExecute = false, RedirectStandardInput = true,
            RedirectStandardOutput = true, CreateNoWindow = true
        })!;
        Set(window, "_engine", engine);
        try
        {
            Selection(window, null);
            Expect(!Get<Button>(window, "ConnectButton").IsEnabled, "Cannot connect before mode is confirmed");

            Receive(window, new { type = "ready", version = typeof(App).Assembly.GetName().Version!.ToString(3), edge_switch = false, scroll_compatibility = false });
            Selection(window, false);
            Expect(Get<RadioButton>(window, "EdgeSwitch").IsEnabled, "Edge selector enabled after startup");
            Receive(window, new
            {
                type = "hotkeys", phone = new { key = 49, modifiers = 3 }, pc = new { key = 50, modifiers = 3 },
                phone_label = "Ctrl + Alt + 1", pc_label = "Ctrl + Alt + 2", keys = new[] { new { value = 49 }, new { value = 50 } }
            });
            Expect(Get<Button>(window, "PhoneHotkeyButton").IsEnabled, "Shortcut controls enabled in shortcut mode");

            Click(window, "EdgeSwitch");
            NextModeCommand(engine, true);
            Selection(window, false);
            Expect(!Get<RadioButton>(window, "HotkeySwitch").IsEnabled, "Wait for acknowledgement");
            Receive(window, new { type = "edge_switch", enabled = true });
            Selection(window, true);
            Expect(Get<ComboBox>(window, "PcEdge").IsEnabled, "Edge settings enabled after confirmation");
            Expect(!Get<Button>(window, "PhoneHotkeyButton").IsEnabled, "Shortcut settings disabled in edge mode");

            // Clicking the already selected option must still apply that mode.
            Click(window, "EdgeSwitch");
            NextModeCommand(engine, true);
            Receive(window, new { type = "edge_switch", enabled = true });
            Selection(window, true);

            Click(window, "HotkeySwitch");
            NextModeCommand(engine, false);
            Receive(window, new { type = "edge_switch", enabled = true, error = "save failed" });
            Selection(window, true);
            Expect(Get<RadioButton>(window, "HotkeySwitch").IsEnabled, "Save failure permits retry");

            Click(window, "HotkeySwitch");
            NextModeCommand(engine, false);
            Invoke(window, "ModeSyncTimedOut");
            Selection(window, null);
            Expect(Get<RadioButton>(window, "EdgeSwitch").IsEnabled, "Timeout unlocks edge selector");
            Expect(Get<RadioButton>(window, "HotkeySwitch").IsEnabled, "Timeout unlocks shortcut selector");
            Click(window, "HotkeySwitch");
            NextModeCommand(engine, false);
            Receive(window, new { type = "edge_switch", enabled = false });
            Selection(window, false);

            Receive(window, new { type = "connection", connected = true });
            Expect(!Get<Button>(window, "ConnectButton").IsEnabled, "Connected state survives mode update");
            Receive(window, new { type = "edge_switch", enabled = true });
            Expect(!Get<Button>(window, "ConnectButton").IsEnabled, "Mode update cannot reconnect an existing connection");

            // A separate bad setting must not prevent mode confirmation.
            Receive(window, new { type = "state", edge_switch = false, speed = "invalid" });
            Selection(window, false);

            var scroll = Get<CheckBox>(window, "ScrollCompatibility");
            Expect(scroll.IsChecked == false && scroll.IsEnabled, "Scroll setting initialized from engine");
            scroll.IsChecked = true;
            scroll.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent, scroll));
            NextModeCommand(engine, true, "scroll_compatibility");
            Expect(scroll.IsChecked == false && !scroll.IsEnabled, "Keep confirmed scroll mode while saving");
            Receive(window, new { type = "scroll_compatibility", enabled = false, error = "save failed" });
            Expect(scroll.IsChecked == false && scroll.IsEnabled, "Failed save permits scroll retry");
            scroll.IsChecked = true;
            scroll.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent, scroll));
            NextModeCommand(engine, true, "scroll_compatibility");
            Invoke(window, "ScrollSyncTimedOut");
            Expect(scroll.IsChecked == null && scroll.IsEnabled, "Scroll timeout unlocks selector with unknown state");
            Receive(window, new { type = "state", scroll_compatibility = true });
            Expect(scroll.IsChecked == true && scroll.IsEnabled, "State query restores scroll setting");

            Receive(window, new { type = "ready" });
            Selection(window, null);
            Expect(!Get<RadioButton>(window, "EdgeSwitch").IsEnabled, "Reject a mixed-version engine");
            Expect(scroll.IsChecked == null && !scroll.IsEnabled, "Unavailable engine clears scroll setting");
            Receive(window, new { type = "state", edge_switch = true });
            Selection(window, null);
            Expect(Get<TextBlock>(window, "StatusText").Text.Contains("版本不一致"), "Keep the version mismatch explanation");

            Console.WriteLine(_checks + " desktop mode checks passed.");
            return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
        finally { Invoke(window, "ExitApplication"); app.Shutdown(); }
    }

    private static void NextModeCommand(Process engine, bool enabled, string name = "edge_switch")
    {
        for (int i = 0; i < 20; ++i)
        {
            var read = Task.Run(() => engine.StandardOutput.ReadLine());
            Expect(read.Wait(3000), "Mode command reaches engine");
            var command = Json.Deserialize<Dictionary<string, object>>(read.Result!);
            if ((string)command["command"] != name) continue;
            Expect((bool)command["enabled"] == enabled, "Correct mode sent");
            return;
        }
        throw new Exception("No mode command received");
    }

    private static void Click(MainWindow window, string name)
    {
        var radio = Get<RadioButton>(window, name);
        Expect(radio.IsEnabled, "Selector is clickable: " + name);
        radio.IsChecked = true;
        radio.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent, radio));
    }

    private static void Selection(MainWindow window, bool? enabled)
    {
        Expect(Get<RadioButton>(window, "EdgeSwitch").IsChecked == (enabled == true), "Confirmed edge selection");
        Expect(Get<RadioButton>(window, "HotkeySwitch").IsChecked == (enabled == false), "Confirmed shortcut selection");
    }

    private static void Expect(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
        ++_checks;
    }
    private static T Get<T>(MainWindow window, string name) => (T)typeof(MainWindow).GetField(name, BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(window)!;
    private static void Set(MainWindow window, string name, object value) => typeof(MainWindow).GetField(name, BindingFlags.NonPublic | BindingFlags.Instance)!.SetValue(window, value);
    private static void Invoke(MainWindow window, string name, params object[] values) => typeof(MainWindow).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Instance)!.Invoke(window, values);
    private static void Receive(MainWindow window, object message) => Invoke(window, "Receive", Json.Serialize(message));
}
