using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace AlasLiteShell;

/// <summary>
/// Polls /api/instances to detect task error interruptions (state == 3) and report live status counts.
/// </summary>
public sealed partial class InstanceMonitor : IDisposable
{
    private readonly string _baseUrl;
    private readonly HttpClient _http;
    private readonly Dictionary<string, int> _lastStates = new(StringComparer.Ordinal);
    private readonly CancellationTokenSource _cts = new();
    private Task? _loopTask;
    private bool _baselineReady;
    private int _lastRunningCount = -1;
    private int _lastErrorCount = -1;
    private bool _updateReadyNotified;

    public event Action<string, string>? TaskInterrupted;
    public event Action<int, int>? StatusSummaryChanged;
    public event Action? UpdateReadyDetected;

    [GeneratedRegex(@"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?\s*\|\s*(CRITICAL|ERROR|WARNING|INFO|DEBUG)\s*\|\s*(.*)$")]
    private static partial Regex LogLineRegex();

    [GeneratedRegex(@"^\[([^\]]+)\]\s+exited\.\s+Reason:\s+(.+)$")]
    private static partial Regex SentinelRegex();

    public InstanceMonitor(string baseUrl, string? authToken)
    {
        _baseUrl = baseUrl.TrimEnd('/');
        var handler = new SocketsHttpHandler { UseProxy = false };
        _http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(2) };
        if (!string.IsNullOrEmpty(authToken))
        {
            _http.DefaultRequestHeaders.TryAddWithoutValidation("X-ALAS-Token", authToken);
        }
    }

    public void Start()
    {
        if (_loopTask != null) return;
        _loopTask = Task.Run(() => PollLoopAsync(_cts.Token));
    }

    private async Task PollLoopAsync(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await PollOnceAsync(ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch
            {
                // Backend temporarily unreachable or shutting down
            }

            try
            {
                await Task.Delay(2000, ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
        }
    }

    private async Task PollOnceAsync(CancellationToken ct)
    {
        using var resp = await _http.GetAsync($"{_baseUrl}/api/instances", ct);
        if (!resp.IsSuccessStatusCode) return;

        await using var stream = await resp.Content.ReadAsStreamAsync(ct);
        using var doc = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
        if (!doc.RootElement.TryGetProperty("instances", out var instancesEl) ||
            instancesEl.ValueKind != JsonValueKind.Array)
        {
            return;
        }

        var runningCount = 0;
        var errorCount = 0;
        var currentNames = new HashSet<string>(StringComparer.Ordinal);
        List<string>? newlyErrored = null;

        foreach (var item in instancesEl.EnumerateArray())
        {
            var name = item.TryGetProperty("name", out var nEl) ? nEl.GetString() : null;
            var state = item.TryGetProperty("state", out var sEl) && sEl.TryGetInt32(out var sVal) ? sVal : 2;
            if (string.IsNullOrEmpty(name)) continue;

            currentNames.Add(name);
            if (state == 1) runningCount++;
            else if (state == 3) errorCount++;

            var hadPrev = _lastStates.TryGetValue(name, out var prevState);
            _lastStates[name] = state;

            if (_baselineReady && state == 3 && (!hadPrev || prevState != 3))
            {
                newlyErrored ??= new List<string>();
                newlyErrored.Add(name);
            }
        }

        // Prune deleted instances
        foreach (var existingName in _lastStates.Keys.Where(k => !currentNames.Contains(k)).ToList())
        {
            _lastStates.Remove(existingName);
        }

        _baselineReady = true;

        if (runningCount != _lastRunningCount || errorCount != _lastErrorCount)
        {
            _lastRunningCount = runningCount;
            _lastErrorCount = errorCount;
            StatusSummaryChanged?.Invoke(runningCount, errorCount);
        }

        if (newlyErrored != null)
        {
            foreach (var instanceName in newlyErrored)
            {
                var summary = await FetchErrorSummaryAsync(instanceName, ct);
                TaskInterrupted?.Invoke(instanceName, summary);
            }
        }

        await CheckFrontendUpdateReadyAsync(ct);
    }

    private async Task CheckFrontendUpdateReadyAsync(CancellationToken ct)
    {
        if (_updateReadyNotified) return;
        try
        {
            using var resp = await _http.GetAsync($"{_baseUrl}/api/updater/frontend", ct);
            if (!resp.IsSuccessStatusCode) return;
            await using var stream = await resp.Content.ReadAsStreamAsync(ct);
            using var doc = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
            if (doc.RootElement.TryGetProperty("update_ready", out var readyEl) &&
                readyEl.ValueKind == JsonValueKind.True)
            {
                _updateReadyNotified = true;
                UpdateReadyDetected?.Invoke();
            }
        }
        catch
        {
            // Ignore transient polling failures
        }
    }

    private async Task<string> FetchErrorSummaryAsync(string instanceName, CancellationToken ct)
    {
        try
        {
            var url = $"{_baseUrl}/api/instances/{Uri.EscapeDataString(instanceName)}/logs/download";
            using var resp = await _http.GetAsync(url, ct);
            if (!resp.IsSuccessStatusCode)
            {
                return "任务异常中断，请打开主窗口查看日志。";
            }
            var text = await resp.Content.ReadAsStringAsync(ct);
            return ExtractErrorSummary(text);
        }
        catch
        {
            return "任务异常中断，请打开主窗口查看日志。";
        }
    }

    internal static string ExtractErrorSummary(string logText)
    {
        if (string.IsNullOrWhiteSpace(logText))
        {
            return "任务异常中断，请打开主窗口查看日志。";
        }

        var lines = logText
            .Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)
            .Select(l => l.Trim())
            .Where(l => l.Length > 0)
            .TakeLast(50)
            .ToArray();

        if (lines.Length == 0)
        {
            return "任务异常中断，请打开主窗口查看日志。";
        }

        string? criticalMsg = null;
        string? failedTaskMsg = null;
        string? errorMsg = null;
        string? sentinelMsg = null;
        string? rawExceptionMsg = null;

        for (var i = lines.Length - 1; i >= 0; i--)
        {
            var line = lines[i];
            var sm = SentinelRegex().Match(line);
            if (sm.Success)
            {
                var reason = sm.Groups[2].Value.Trim();
                if (reason is "Manual stop" or "Finish" or "Update")
                {
                    break;
                }
                sentinelMsg ??= $"异常退出: {reason}";
                continue;
            }

            var m = LogLineRegex().Match(line);
            if (m.Success)
            {
                var level = m.Groups[1].Value;
                var msg = m.Groups[2].Value.Trim();
                if (msg.StartsWith("Start scheduler loop:", StringComparison.OrdinalIgnoreCase) ||
                    msg.StartsWith("Started fake ALAS", StringComparison.OrdinalIgnoreCase))
                {
                    break;
                }
                if (msg.StartsWith("Possible reason #", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                if (level == "CRITICAL")
                {
                    if (msg.Contains("failed", StringComparison.OrdinalIgnoreCase))
                    {
                        failedTaskMsg ??= msg;
                    }
                    else
                    {
                        criticalMsg ??= msg;
                    }
                }
                else if (level == "ERROR")
                {
                    errorMsg ??= msg;
                }
                continue;
            }

            if (rawExceptionMsg == null && !line.StartsWith("File \"", StringComparison.Ordinal) &&
                !line.StartsWith("Traceback", StringComparison.Ordinal))
            {
                rawExceptionMsg = line;
            }
        }

        if (failedTaskMsg != null && criticalMsg != null)
        {
            return $"{failedTaskMsg} ({criticalMsg})";
        }
        return criticalMsg ?? failedTaskMsg ?? errorMsg ?? sentinelMsg ?? rawExceptionMsg ?? lines[^1];
    }

    public void Dispose()
    {
        _cts.Cancel();
        _cts.Dispose();
        _http.Dispose();
    }
}
