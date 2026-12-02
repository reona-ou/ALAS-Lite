using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Windows;

namespace AlasLiteShell;

public partial class App : System.Windows.Application
{
    private Mutex? _instanceMutex;
    private EventWaitHandle? _showWindowEvent;
    private CancellationTokenSource? _ipcCts;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var smokeMode = e.Args.Contains("--smoke", StringComparer.OrdinalIgnoreCase);

        if (!smokeMode && !TryAcquireSingleInstance())
        {
            Shutdown(0);
            return;
        }

        var window = new MainWindow(smokeMode);
        MainWindow = window;
        if (smokeMode)
        {
            window.ShowInTaskbar = false;
            window.WindowState = WindowState.Minimized;
        }
        else
        {
            StartShowListener(window);
        }
        window.Show();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _ipcCts?.Cancel();
        _ipcCts?.Dispose();
        _showWindowEvent?.Dispose();
        if (_instanceMutex != null)
        {
            try
            {
                _instanceMutex.ReleaseMutex();
            }
            catch
            {
                // Ignore if already released
            }
            _instanceMutex.Dispose();
        }
        base.OnExit(e);
    }

    private bool TryAcquireSingleInstance()
    {
        var rootDir = AppContext.BaseDirectory
            .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            .ToLowerInvariant();
        var hash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(rootDir)))[..16];

        var mutexName = $"Local\\AlasLiteShell_{hash}_Mutex";
        var eventName = $"Local\\AlasLiteShell_{hash}_Show";

        _instanceMutex = new Mutex(initiallyOwned: true, mutexName, out var createdNew);
        _showWindowEvent = new EventWaitHandle(false, EventResetMode.AutoReset, eventName);

        if (!createdNew)
        {
            try
            {
                _showWindowEvent.Set();
            }
            catch
            {
                // Ignore signaling errors
            }
            _instanceMutex.Dispose();
            _instanceMutex = null;
            return false;
        }

        return true;
    }

    private void StartShowListener(MainWindow window)
    {
        if (_showWindowEvent == null) return;
        _ipcCts = new CancellationTokenSource();
        var ct = _ipcCts.Token;
        var waitEvent = _showWindowEvent;

        Task.Run(() =>
        {
            var handles = new WaitHandle[] { waitEvent, ct.WaitHandle };
            while (!ct.IsCancellationRequested)
            {
                var idx = WaitHandle.WaitAny(handles);
                if (idx == 0 && !ct.IsCancellationRequested)
                {
                    _ = Dispatcher.BeginInvoke(() => window.RestoreFromTray());
                }
                else
                {
                    break;
                }
            }
        }, ct);
    }
}
