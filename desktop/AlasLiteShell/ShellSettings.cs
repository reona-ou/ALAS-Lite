using System.IO;
using System.Text.Json;

namespace AlasLiteShell;

/// <summary>
/// Persists desktop shell tray and notification preferences in config/shell_settings.json.
/// </summary>
public sealed class ShellSettings
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
    };

    public bool CloseToTray { get; set; } = true;
    public bool MinimizeToTray { get; set; } = false;
    public bool NotifyOnTaskError { get; set; } = true;

    public static ShellSettings Load(string rootDir)
    {
        var path = GetSettingsPath(rootDir);
        if (!File.Exists(path))
        {
            return new ShellSettings();
        }
        try
        {
            var json = File.ReadAllText(path);
            return JsonSerializer.Deserialize<ShellSettings>(json, JsonOptions) ?? new ShellSettings();
        }
        catch
        {
            return new ShellSettings();
        }
    }

    public void Save(string rootDir)
    {
        try
        {
            var path = GetSettingsPath(rootDir);
            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }
            File.WriteAllText(path, JsonSerializer.Serialize(this, JsonOptions));
        }
        catch
        {
            // Ignore write errors in read-only directories
        }
    }

    private static string GetSettingsPath(string rootDir) =>
        Path.Combine(rootDir, "config", "shell_settings.json");
}
