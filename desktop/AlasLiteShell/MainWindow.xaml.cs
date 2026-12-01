using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace AlasLiteShell;

public partial class MainWindow : Window
{
    private const int DWMWA_USE_IMMERSIVE_DARK_MODE = 20;

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    private readonly BackendHost _backend;
    private readonly bool _smokeMode;
    private readonly CancellationTokenSource _cts = new();

    public MainWindow(bool smokeMode = false)
    {
        _smokeMode = smokeMode;
        InitializeComponent();

        var rootDir = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        _backend = new BackendHost(rootDir);

        SourceInitialized += (_, _) => ApplySystemTitleBarTheme();
        Loaded += OnLoaded;
        Closed += (_, _) =>
        {
            _cts.Cancel();
            _backend.Dispose();
        };
    }

    private void ApplySystemTitleBarTheme()
    {
        var hwnd = new WindowInteropHelper(this).Handle;
        if (hwnd == IntPtr.Zero) return;

        var isDark = 1;
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            if (key?.GetValue("AppsUseLightTheme") is int lightVal && lightVal == 1)
            {
                isDark = 0;
            }
        }
        catch
        {
            // Default to dark title bar matching app canvas
        }

        _ = DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ref isDark, sizeof(int));
    }

    private async void OnLoaded(object sender, RoutedEventArgs e)
    {
        try
        {
            await _backend.StartAsync(_cts.Token);

            if (_smokeMode)
            {
                var logDir = Path.Combine(_backend.RootDir, "log");
                Directory.CreateDirectory(logDir);
                File.WriteAllText(
                    Path.Combine(logDir, "smoke_shell.txt"),
                    $"DOTNET_SHELL_SMOKE_OK url={_backend.BaseUrl}"
                );
                Close();
                return;
            }

            var cacheDir = Path.Combine(_backend.RootDir, "config", "webview2_cache");
            Directory.CreateDirectory(cacheDir);
            var env = await CoreWebView2Environment.CreateAsync(userDataFolder: cacheDir);
            await WebView.EnsureCoreWebView2Async(env);

            WebView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
            WebView.CoreWebView2.Settings.AreDevToolsEnabled = true;
            WebView.CoreWebView2.Settings.IsStatusBarEnabled = false;
            WebView.Source = new Uri(_backend.BaseUrl);

            WebView.NavigationCompleted += (_, _) =>
            {
                LoadingPanel.Visibility = Visibility.Collapsed;
                WebView.Visibility = Visibility.Visible;
            };
        }
        catch (OperationCanceledException)
        {
            // Window closed during startup
        }
        catch (Exception ex)
        {
            if (_smokeMode)
            {
                var logDir = Path.Combine(_backend.RootDir, "log");
                Directory.CreateDirectory(logDir);
                File.WriteAllText(Path.Combine(logDir, "smoke_shell_error.txt"), ex.ToString());
                Close();
                return;
            }
            StatusText.Text = "启动失败";
            SubStatusText.Text = ex.Message;
            MessageBox.Show(this, ex.Message, "ALAS Lite 启动错误", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }
}
