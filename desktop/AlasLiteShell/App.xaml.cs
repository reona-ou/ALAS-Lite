using System.Windows;

namespace AlasLiteShell;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var smokeMode = e.Args.Contains("--smoke", StringComparer.OrdinalIgnoreCase);
        var window = new MainWindow(smokeMode);
        MainWindow = window;
        if (smokeMode)
        {
            window.ShowInTaskbar = false;
            window.WindowState = WindowState.Minimized;
        }
        window.Show();
    }
}
