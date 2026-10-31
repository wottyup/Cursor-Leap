using System.Configuration;
using System.Threading;
using System.Windows;

namespace CursorLeap.Desktop;

/// <summary>
/// Interaction logic for App.xaml
/// </summary>
public partial class App : Application
{
    private Mutex? _singleInstance;
    protected override void OnStartup(StartupEventArgs e)
    {
        _singleInstance = new Mutex(true, "Local\\wotty-Cursor-Leap-Desktop", out var created);
        if (!created)
        {
            MessageBox.Show("键鼠跨屏已经在运行，请先关闭已有窗口。", "键鼠跨屏");
            Shutdown();
            return;
        }
        base.OnStartup(e);
    }
    protected override void OnExit(ExitEventArgs e)
    {
        _singleInstance?.Dispose();
        base.OnExit(e);
    }
}
