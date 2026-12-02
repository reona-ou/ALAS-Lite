using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text.RegularExpressions;

namespace AlasLiteShell;

public sealed class BackendHost : IDisposable
{
    private Process? _process;
    private StreamWriter? _logWriter;
    private volatile bool _disposing;
    private volatile bool _started;

    public string RootDir { get; }
    public int Port { get; private set; }
    public string BaseUrl => $"http://127.0.0.1:{Port}";

    public event Action<int>? UnexpectedExit;

    public BackendHost(string rootDir)
    {
        RootDir = rootDir;
    }

    public static bool IsInsideTempArchiveDir(string dir)
    {
        var full = Path.GetFullPath(dir).ToLowerInvariant();
        var temp = Path.GetFullPath(Path.GetTempPath()).ToLowerInvariant();
        return full.StartsWith(temp, StringComparison.OrdinalIgnoreCase) &&
               (full.Contains("rar$") || full.Contains("7z") || full.Contains("temp"));
    }

    public string? FindPythonExecutable()
    {
        var candidates = new[]
        {
            Path.Combine(RootDir, "toolkit", "python.exe"),
            Path.Combine(RootDir, "runtime", "python", "python.exe"),
            Path.Combine(RootDir, ".venv", "Scripts", "python.exe"),
        };

        foreach (var candidate in candidates)
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        var pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        foreach (var segment in pathEnv.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var exe = Path.Combine(segment.Trim(), "python.exe");
            if (File.Exists(exe) && !exe.Contains("WindowsApps", StringComparison.OrdinalIgnoreCase))
            {
                return exe;
            }
        }

        var profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        foreach (var condaBase in new[] { "miniconda3", "anaconda3" })
        {
            var exe = Path.Combine(profile, condaBase, "python.exe");
            if (File.Exists(exe))
            {
                return exe;
            }
        }

        return null;
    }

    private int ReadPreferredPort()
    {
        var deployFile = Path.Combine(RootDir, "config", "deploy.yaml");
        if (!File.Exists(deployFile)) return 22267;
        foreach (var rawLine in File.ReadLines(deployFile))
        {
            var line = rawLine.Split('#', 2)[0];
            var m = Regex.Match(line, @"^\s*WebuiPort\s*:\s*(\d+)\s*$");
            if (m.Success && int.TryParse(m.Groups[1].Value, out var port) && port > 0 && port < 65536)
            {
                return port;
            }
        }
        return 22267;
    }

    public string? ReadDeployPassword()
    {
        var deployFile = Path.Combine(RootDir, "config", "deploy.yaml");
        if (!File.Exists(deployFile)) return null;
        foreach (var rawLine in File.ReadLines(deployFile))
        {
            var line = rawLine.Split('#', 2)[0];
            var m = Regex.Match(line, @"^\s*Password\s*:\s*(.*?)\s*$");
            if (!m.Success) continue;

            var val = m.Groups[1].Value.Trim();
            if (val.Length >= 2 &&
                ((val.StartsWith('"') && val.EndsWith('"')) || (val.StartsWith('\'') && val.EndsWith('\''))))
            {
                val = val[1..^1];
            }
            if (string.IsNullOrEmpty(val) ||
                val.Equals("null", StringComparison.OrdinalIgnoreCase) ||
                val.Equals("none", StringComparison.OrdinalIgnoreCase) ||
                val == "~")
            {
                return null;
            }
            return val;
        }
        return null;
    }

    private static int PickFreePort(int preferred)
    {
        try
        {
            using var listener = new TcpListener(IPAddress.Loopback, preferred);
            listener.ExclusiveAddressUse = true;
            listener.Start();
            listener.Stop();
            return preferred;
        }
        catch (SocketException)
        {
            using var fallback = new TcpListener(IPAddress.Loopback, 0);
            fallback.Start();
            var port = ((IPEndPoint)fallback.LocalEndpoint).Port;
            fallback.Stop();
            return port;
        }
    }

    public async Task StartAsync(bool disableAutoUpdate = false, CancellationToken ct = default)
    {
        if (IsInsideTempArchiveDir(RootDir))
        {
            throw new InvalidOperationException("请先将压缩包解压到普通文件夹后再运行 AlasLite.exe。");
        }

        var pythonExe = FindPythonExecutable()
            ?? throw new FileNotFoundException(
                "未找到 toolkit\\python.exe 或本机 Python 环境。\n" +
                "如果您使用的是精简覆盖版 (ALAS-Lite-Overlay.zip)，请将其解压覆盖到已有 AzurLaneAutoScript 根目录；\n" +
                "如果是新电脑或空白目录，请下载完整版 (ALAS-Lite-Full.zip)。");

        Port = PickFreePort(ReadPreferredPort());

        var logDir = Path.Combine(RootDir, "log");
        Directory.CreateDirectory(logDir);
        _logWriter = new StreamWriter(Path.Combine(logDir, "alas_lite_shell.log"), append: true)
        {
            AutoFlush = true,
        };

        var extraArgs = disableAutoUpdate ? " --no-auto-update" : string.Empty;
        var psi = new ProcessStartInfo
        {
            FileName = pythonExe,
            Arguments = $"-m backend.launch_lite --host 127.0.0.1 --port {Port}{extraArgs}",
            WorkingDirectory = RootDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };

        var pyDir = Path.GetDirectoryName(pythonExe) ?? RootDir;
        var toolkitDir = Path.Combine(RootDir, "toolkit");
        var gitBin = Path.Combine(toolkitDir, "Git", "mingw64", "bin");
        var currentPath = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        psi.Environment["PATH"] = $"{pyDir};{toolkitDir};{Path.Combine(toolkitDir, "Scripts")};{gitBin};{currentPath}";
        psi.Environment["PYTHONUTF8"] = "1";

        _process = Process.Start(psi) ?? throw new InvalidOperationException("无法启动后端 Python 进程。");
        _process.EnableRaisingEvents = true;
        _process.Exited += (_, _) =>
        {
            if (_disposing || !_started) return;
            var exitCode = 0;
            try
            {
                exitCode = _process?.ExitCode ?? -1;
            }
            catch
            {
                exitCode = -1;
            }
            UnexpectedExit?.Invoke(exitCode);
        };
        _process.OutputDataReceived += (_, e) => { if (e.Data != null) _logWriter?.WriteLine(e.Data); };
        _process.ErrorDataReceived += (_, e) => { if (e.Data != null) _logWriter?.WriteLine(e.Data); };
        _process.BeginOutputReadLine();
        _process.BeginErrorReadLine();

        using var handler = new SocketsHttpHandler { UseProxy = false };
        using var http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(1) };
        var deadline = DateTime.UtcNow.AddSeconds(20);
        while (DateTime.UtcNow < deadline)
        {
            ct.ThrowIfCancellationRequested();
            if (_process.HasExited)
            {
                throw new InvalidOperationException($"后端进程提前退出（exit code {_process.ExitCode}），请检查 log\\alas_lite_shell.log。");
            }
            try
            {
                using var resp = await http.GetAsync($"{BaseUrl}/api/system", ct);
                if (resp.IsSuccessStatusCode)
                {
                    _started = true;
                    return;
                }
            }
            catch
            {
                // Backend still warming up
            }
            await Task.Delay(120, ct);
        }

        throw new TimeoutException("等待后端服务就绪超时，请检查 log\\alas_lite_shell.log。");
    }

    public void Dispose()
    {
        _disposing = true;
        try
        {
            if (_process is { HasExited: false })
            {
                _process.Kill(entireProcessTree: true);
                _process.WaitForExit(2000);
            }
        }
        catch
        {
            // Best-effort cleanup
        }
        finally
        {
            _process?.Dispose();
            _process = null;
            _logWriter?.Dispose();
            _logWriter = null;
        }
    }
}
