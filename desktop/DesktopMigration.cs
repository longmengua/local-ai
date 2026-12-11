namespace LocalAI;

internal static class DesktopMigration
{
    public static bool IsPending(string targetRuntime)
    {
        if (File.Exists(Path.Combine(targetRuntime, "desktop-data-migration-v1")))
            return false;

        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var source = Path.Combine(local, "LocalCodingAssistant", "backend");
        var legacyRuntime = Path.Combine(source, ".runtime");
        return File.Exists(Path.Combine(source, ".env")) ||
            (Directory.Exists(legacyRuntime) && Directory.EnumerateFileSystemEntries(legacyRuntime).Any());
    }
}
