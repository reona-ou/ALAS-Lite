using System.IO;
using System.Text.Json;

namespace AlasLiteShell;

/// <summary>
/// Persists desktop shell tray and notification preferences in config/alas_lite/shell_settings.json.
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
        var legacyPath = GetLegacySettingsPath(rootDir);

        if (File.Exists(path))
        {
            TryDeleteLegacyIfShellSettings(legacyPath);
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

        if (File.Exists(legacyPath))
        {
            try
            {
                var raw = File.ReadAllText(legacyPath);
                if (IsShellSettingsJson(raw))
                {
                    var migrated = JsonSerializer.Deserialize<ShellSettings>(raw, JsonOptions) ?? new ShellSettings();
                    migrated.Save(rootDir);
                    File.Delete(legacyPath);
                    return migrated;
                }
            }
            catch
            {
                // Ignore migration failure
            }
        }

        return new ShellSettings();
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
            TryDeleteLegacyIfShellSettings(GetLegacySettingsPath(rootDir));
        }
        catch
        {
            // Ignore write errors in read-only directories
        }
    }

    private static bool IsShellSettingsJson(string raw) =>
        raw.Contains("CloseToTray", StringComparison.Ordinal) ||
        raw.Contains("MinimizeToTray", StringComparison.Ordinal) ||
        raw.Contains("NotifyOnTaskError", StringComparison.Ordinal);

    private static void TryDeleteLegacyIfShellSettings(string legacyPath)
    {
        try
        {
            if (!File.Exists(legacyPath)) return;
            var raw = File.ReadAllText(legacyPath);
            if (IsShellSettingsJson(raw))
            {
                File.Delete(legacyPath);
            }
        }
        catch
        {
            // Ignore cleanup failure
        }
    }

    private static string GetSettingsPath(string rootDir) =>
        Path.Combine(rootDir, "config", "alas_lite", "shell_settings.json");

    private static string GetLegacySettingsPath(string rootDir) =>
        Path.Combine(rootDir, "config", "shell_settings.json");
}
