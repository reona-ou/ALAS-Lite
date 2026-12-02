using System.Drawing;
using System.Windows.Forms;

namespace AlasLiteShell;

public enum TrayNotificationKind
{
    Info,
    Warning,
    Error,
}

/// <summary>
/// Encapsulates the Windows system tray icon, context menu, and native Windows notifications.
/// </summary>
public sealed class TrayHost : IDisposable
{
    private readonly NotifyIcon _notifyIcon;
    private readonly ContextMenuStrip _menu;
    private readonly ToolStripMenuItem _closeToTrayItem;
    private readonly ToolStripMenuItem _minimizeToTrayItem;
    private readonly ToolStripMenuItem _notifyErrorItem;
    private readonly Icon _trayIcon;
    private string? _lastNotifiedInstance;
    private bool _disposed;

    public event Action? ShowRequested;
    public event Action? HideRequested;
    public event Action? ExitRequested;
    public event Action<string?>? NotificationClicked;
    public event Action<bool>? CloseToTrayChanged;
    public event Action<bool>? MinimizeToTrayChanged;
    public event Action<bool>? NotifyOnTaskErrorChanged;

    public TrayHost(ShellSettings settings)
    {
        _trayIcon = LoadAppIcon();
        _menu = new ContextMenuStrip();

        var showItem = new ToolStripMenuItem("显示主窗口")
        {
            Font = new Font(_menu.Font, FontStyle.Bold),
        };
        showItem.Click += (_, _) => ShowRequested?.Invoke();

        var hideItem = new ToolStripMenuItem("隐藏到右下角");
        hideItem.Click += (_, _) => HideRequested?.Invoke();

        _closeToTrayItem = new ToolStripMenuItem("关闭按钮缩到右下角")
        {
            CheckOnClick = true,
            Checked = settings.CloseToTray,
        };
        _closeToTrayItem.CheckedChanged += (_, _) => CloseToTrayChanged?.Invoke(_closeToTrayItem.Checked);

        _minimizeToTrayItem = new ToolStripMenuItem("最小化时缩到右下角")
        {
            CheckOnClick = true,
            Checked = settings.MinimizeToTray,
        };
        _minimizeToTrayItem.CheckedChanged += (_, _) => MinimizeToTrayChanged?.Invoke(_minimizeToTrayItem.Checked);

        _notifyErrorItem = new ToolStripMenuItem("任务中断报错时弹通知")
        {
            CheckOnClick = true,
            Checked = settings.NotifyOnTaskError,
        };
        _notifyErrorItem.CheckedChanged += (_, _) => NotifyOnTaskErrorChanged?.Invoke(_notifyErrorItem.Checked);

        var exitItem = new ToolStripMenuItem("退出 ALAS Lite");
        exitItem.Click += (_, _) => ExitRequested?.Invoke();

        _menu.Items.Add(showItem);
        _menu.Items.Add(hideItem);
        _menu.Items.Add(new ToolStripSeparator());
        _menu.Items.Add(_closeToTrayItem);
        _menu.Items.Add(_minimizeToTrayItem);
        _menu.Items.Add(_notifyErrorItem);
        _menu.Items.Add(new ToolStripSeparator());
        _menu.Items.Add(exitItem);

        _notifyIcon = new NotifyIcon
        {
            Icon = _trayIcon,
            Text = "ALAS Lite",
            ContextMenuStrip = _menu,
            Visible = true,
        };

        _notifyIcon.MouseClick += (_, e) =>
        {
            if (e.Button == MouseButtons.Left)
            {
                ShowRequested?.Invoke();
            }
        };
        _notifyIcon.DoubleClick += (_, _) => ShowRequested?.Invoke();
        _notifyIcon.BalloonTipClicked += (_, _) => NotificationClicked?.Invoke(_lastNotifiedInstance);
    }

    public void UpdateStatusTooltip(int runningCount, int errorCount)
    {
        if (_disposed) return;
        string text;
        if (errorCount > 0)
        {
            text = $"ALAS Lite · {errorCount} 个实例异常";
        }
        else if (runningCount > 0)
        {
            text = $"ALAS Lite · {runningCount} 个实例运行中";
        }
        else
        {
            text = "ALAS Lite";
        }
        _notifyIcon.Text = Truncate(text, 63);
    }

    public void ShowNotification(
        string title,
        string message,
        TrayNotificationKind kind = TrayNotificationKind.Info,
        string? instanceName = null)
    {
        if (_disposed) return;

        _lastNotifiedInstance = instanceName;
        var icon = kind switch
        {
            TrayNotificationKind.Error => ToolTipIcon.Error,
            TrayNotificationKind.Warning => ToolTipIcon.Warning,
            _ => ToolTipIcon.Info,
        };

        var safeTitle = Truncate(string.IsNullOrWhiteSpace(title) ? "ALAS Lite" : title.Trim(), 63);
        var safeBody = Truncate(string.IsNullOrWhiteSpace(message) ? "请打开主窗口查看详情。" : message.Trim(), 250);
        _notifyIcon.ShowBalloonTip(8000, safeTitle, safeBody, icon);
    }

    private static string Truncate(string value, int maxLen)
    {
        if (value.Length <= maxLen) return value;
        return maxLen <= 3 ? value[..maxLen] : string.Concat(value[..(maxLen - 3)], "...");
    }

    private static Icon LoadAppIcon()
    {
        try
        {
            var streamInfo = System.Windows.Application.GetResourceStream(new Uri("pack://application:,,,/icon.ico"));
            if (streamInfo?.Stream != null)
            {
                using var stream = streamInfo.Stream;
                return new Icon(stream);
            }
        }
        catch
        {
            // Fallback below
        }

        try
        {
            var exePath = Environment.ProcessPath;
            if (!string.IsNullOrEmpty(exePath))
            {
                var associated = Icon.ExtractAssociatedIcon(exePath);
                if (associated != null) return associated;
            }
        }
        catch
        {
            // Fallback below
        }

        return (Icon)SystemIcons.Application.Clone();
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _notifyIcon.Visible = false;
        _notifyIcon.Dispose();
        _menu.Dispose();
        _trayIcon.Dispose();
    }
}
