using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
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
    private readonly ShellSettings _settings;
    private readonly TrayHost? _trayHost;
    private readonly bool _smokeMode;
    private readonly CancellationTokenSource _cts = new();

    private InstanceMonitor? _monitor;
    private bool _isExplicitExit;
    private bool _hasShownHideHint;

    public MainWindow(bool smokeMode = false)
    {
        _smokeMode = smokeMode;
        InitializeComponent();

        var rootDir = AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        _backend = new BackendHost(rootDir);
        _settings = ShellSettings.Load(rootDir);

        if (!_smokeMode)
        {
            _trayHost = new TrayHost(_settings);
            _trayHost.ShowRequested += () => RestoreFromTray();
            _trayHost.HideRequested += () => HideToTray(showHint: false);
            _trayHost.ExitRequested += ExitApplication;
            _trayHost.NotificationClicked += instanceName => RestoreFromTray(instanceName);
            _trayHost.CloseToTrayChanged += enabled =>
            {
                _settings.CloseToTray = enabled;
                _settings.Save(_backend.RootDir);
            };
            _trayHost.MinimizeToTrayChanged += enabled =>
            {
                _settings.MinimizeToTray = enabled;
                _settings.Save(_backend.RootDir);
            };
            _trayHost.NotifyOnTaskErrorChanged += enabled =>
            {
                _settings.NotifyOnTaskError = enabled;
                _settings.Save(_backend.RootDir);
            };

            _backend.UnexpectedExit += exitCode => Dispatcher.BeginInvoke(() => OnBackendUnexpectedExit(exitCode));
        }

        SourceInitialized += (_, _) => ApplySystemTitleBarTheme();
        Loaded += OnLoaded;
        Closing += OnClosing;
        StateChanged += OnStateChanged;
        Closed += OnClosed;
    }

    public void HideToTray(bool showHint)
    {
        if (_smokeMode || _isExplicitExit) return;

        ShowInTaskbar = false;
        Hide();

        if (showHint && !_hasShownHideHint)
        {
            _hasShownHideHint = true;
            _trayHost?.ShowNotification(
                "ALAS Lite 已缩到右下角",
                "后台任务将继续运行，左键点击托盘图标可恢复窗口。",
                TrayNotificationKind.Info
            );
        }
    }

    public void RestoreFromTray(string? focusInstanceName = null)
    {
        if (_isExplicitExit) return;

        if (!IsVisible)
        {
            Show();
        }
        ShowInTaskbar = true;
        if (WindowState == WindowState.Minimized)
        {
            WindowState = WindowState.Normal;
        }
        Activate();
        Topmost = true;
        Topmost = false;
        Focus();

        if (!string.IsNullOrEmpty(focusInstanceName) && WebView.CoreWebView2 != null)
        {
            try
            {
                var payload = JsonSerializer.Serialize(new { type = "focus-instance", name = focusInstanceName });
                WebView.CoreWebView2.PostWebMessageAsJson(payload);
            }
            catch
            {
                // Ignore webview messaging errors
            }
        }
    }

    public void ExitApplication()
    {
        if (_isExplicitExit) return;
        _isExplicitExit = true;
        Close();
    }

    private void OnClosing(object? sender, CancelEventArgs e)
    {
        if (!_isExplicitExit && !_smokeMode && _settings.CloseToTray)
        {
            e.Cancel = true;
            HideToTray(showHint: true);
        }
    }

    private void OnStateChanged(object? sender, EventArgs e)
    {
        if (!_isExplicitExit && !_smokeMode && _settings.MinimizeToTray && WindowState == WindowState.Minimized)
        {
            HideToTray(showHint: true);
        }
    }

    private void OnClosed(object? sender, EventArgs e)
    {
        _isExplicitExit = true;
        _monitor?.Dispose();
        _monitor = null;
        _trayHost?.Dispose();
        _cts.Cancel();
        _backend.Dispose();
        System.Windows.Application.Current?.Shutdown();
    }

    private void OnTaskInterrupted(string instanceName, string summary)
    {
        if (!_settings.NotifyOnTaskError || _isExplicitExit) return;
        _trayHost?.ShowNotification(
            $"ALAS 任务中断报错 · {instanceName}",
            summary,
            TrayNotificationKind.Error,
            instanceName
        );
    }

    private void OnBackendUnexpectedExit(int exitCode)
    {
        if (_isExplicitExit || _smokeMode) return;
        _trayHost?.UpdateStatusTooltip(runningCount: 0, errorCount: 1);
        _trayHost?.ShowNotification(
            "ALAS Lite 后台服务异常退出",
            $"后端进程意外终止 (exit code {exitCode})，请检查 log\\alas_lite_shell.log。",
            TrayNotificationKind.Error
        );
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
            await _backend.StartAsync(disableAutoUpdate: _smokeMode, ct: _cts.Token);

            if (_smokeMode)
            {
                var logDir = Path.Combine(_backend.RootDir, "log");
                Directory.CreateDirectory(logDir);
                File.WriteAllText(
                    Path.Combine(logDir, "smoke_shell.txt"),
                    $"DOTNET_SHELL_SMOKE_OK url={_backend.BaseUrl}"
                );
                ExitApplication();
                return;
            }

            _monitor = new InstanceMonitor(_backend.BaseUrl, _backend.ReadDeployPassword());
            _monitor.TaskInterrupted += (name, summary) =>
                Dispatcher.BeginInvoke(() => OnTaskInterrupted(name, summary));
            _monitor.StatusSummaryChanged += (running, error) =>
                Dispatcher.BeginInvoke(() => _trayHost?.UpdateStatusTooltip(running, error));
            _monitor.UpdateReadyDetected += () =>
                Dispatcher.BeginInvoke(ExitApplication);
            _monitor.Start();

            var cacheDir = Path.Combine(_backend.RootDir, "config", "webview2_cache");
            Directory.CreateDirectory(cacheDir);
            var env = await CoreWebView2Environment.CreateAsync(userDataFolder: cacheDir);
            await WebView.EnsureCoreWebView2Async(env);

            WebView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
            WebView.CoreWebView2.Settings.AreDevToolsEnabled = true;
            WebView.CoreWebView2.Settings.IsStatusBarEnabled = false;
            WebView.CoreWebView2.WebMessageReceived += OnWebMessageReceived;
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
                ExitApplication();
                return;
            }
            StatusText.Text = "启动失败";
            SubStatusText.Text = ex.Message;
            System.Windows.MessageBox.Show(this, ex.Message, "ALAS Lite 启动错误", MessageBoxButton.OK, MessageBoxImage.Error);
            ExitApplication();
        }
    }

    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        try
        {
            using var doc = JsonDocument.Parse(e.WebMessageAsJson);
            var type = doc.RootElement.TryGetProperty("type", out var typeEl) ? typeEl.GetString() : null;
            if (type == "minimize-to-tray")
            {
                HideToTray(showHint: true);
            }
            else if (type == "prepare-for-update")
            {
                ExitApplication();
            }
        }
        catch
        {
            // Ignore malformed web messages
        }
    }
}
