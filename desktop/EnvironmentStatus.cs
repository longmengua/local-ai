using System.ComponentModel;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace LocalAI;

internal sealed record EnvironmentComponent(string Name, bool Installed, string? Version, string Activity);
internal sealed record EnvironmentModel(string Name, long Bytes, bool Complete);
internal sealed record EnvironmentSnapshot(EnvironmentComponent[] Components, EnvironmentModel[]? Models);

internal static partial class EnvironmentStatus
{
    private static readonly HttpClient Http = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    {
        Timeout = TimeSpan.FromSeconds(3)
    };
    private const string Running = "執行中";
    private const string Offline = "未執行";
    private const string Unknown = "無法確認";
    private const string NotReady = "尚未就緒";

    public static async Task<EnvironmentSnapshot> ReadAsync(string backend, string modelFolder, string desktopVersion,
        string? webViewVersion, int modelPort, int webPort, int agentPort, CancellationToken cancellation)
    {
        var runtime = Path.Combine(backend, ".runtime");
        var ollama = Path.Combine(runtime, "ollama", "ollama.exe");
        var codex = Path.Combine(runtime, "codex", "bin", "codex.exe");
        var python = Path.Combine(backend, ".venv");
        var webUi = Path.Combine(runtime, "open-webui-venv");
        var terminal = Path.Combine(runtime, "open-terminal-venv");
        var localOllama = $"http://127.0.0.1:{modelPort}";
        var ollamaProbe = ProbeAsync(modelPort, "/api/version", root => String(root, "version"), cancellation);
        var webProbe = ProbeAsync(webPort, "/api/local-ai/health", root =>
            root.TryGetProperty("status", out var status) && status.ValueKind == JsonValueKind.True &&
            root.TryGetProperty("host_approval", out var approval) && approval.ValueKind == JsonValueKind.True
                ? "" : null, cancellation);
        var agentProbe = ProbeAsync(agentPort, "/health", root => String(root, "status") == "ok" ? "" : null, cancellation);
        var codexVersion = ExecutableVersionAsync(codex, null, cancellation);
        var inventory = Task.Run(() => ReadModels(modelFolder, cancellation), cancellation);
        await Task.WhenAll(ollamaProbe, webProbe, agentProbe, codexVersion, inventory).ConfigureAwait(false);
        var (modelActivity, modelVersion) = await ollamaProbe.ConfigureAwait(false);
        modelVersion ??= await ExecutableVersionAsync(ollama, localOllama, cancellation).ConfigureAwait(false);
        var (agentActivity, _) = await agentProbe.ConfigureAwait(false);
        var components = new EnvironmentComponent[]
        {
            new("Local AI", true, desktopVersion, Running),
            new("Ollama", File.Exists(ollama), modelVersion, modelActivity),
            new("Open WebUI", File.Exists(Path.Combine(webUi, "Scripts", "python.exe")) &&
                PackagePresent(webUi, "open_webui"), PackageVersion(webUi, "open_webui"),
                (await webProbe.ConfigureAwait(false)).Activity),
            new("Open Terminal", File.Exists(Path.Combine(terminal, "Scripts", "open-terminal.exe")),
                PackageVersion(terminal, "open_terminal"), agentActivity),
            new("Windows Codex", File.Exists(codex), await codexVersion.ConfigureAwait(false),
                CodexActivity(codex)),
            new("Python", File.Exists(Path.Combine(python, "Scripts", "python.exe")),
                PythonVersion(python), "—"),
            new("Microsoft WebView2", webViewVersion is not null, webViewVersion, "—"),
        };
        return new(components, await inventory.ConfigureAwait(false));
    }

    private static async Task<(string Activity, string? Version)> ProbeAsync(int port, string path,
        Func<JsonElement, string?> validate, CancellationToken cancellation)
    {
        try
        {
            using var response = await Http.GetAsync($"http://127.0.0.1:{port}{path}", cancellation).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) return (NotReady, null);
            using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync(cancellation).ConfigureAwait(false));
            if (json.RootElement.ValueKind != JsonValueKind.Object) return (NotReady, null);
            var version = validate(json.RootElement);
            return version is null ? (NotReady, null) : (Running, version.Length == 0 ? null : version);
        }
        catch (HttpRequestException error) when (error.InnerException is SocketException { SocketErrorCode: SocketError.ConnectionRefused })
        {
            return (Offline, null);
        }
        catch (OperationCanceledException) when (!cancellation.IsCancellationRequested) { return (Unknown, null); }
        catch (HttpRequestException) { return (Unknown, null); }
        catch (JsonException) { return (NotReady, null); }
    }

    private static string? String(JsonElement json, string name) =>
        json.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static bool PackagePresent(string venv, string package) =>
        File.Exists(Path.Combine(venv, "Lib", "site-packages", package, "__init__.py"));

    private static string? PackageVersion(string venv, string package)
    {
        var packages = Path.Combine(venv, "Lib", "site-packages");
        try
        {
            var versions = Directory.Exists(packages) ? Directory.GetDirectories(packages, package + "-*.dist-info") : [];
            return versions.Length == 1 ? Path.GetFileName(versions[0])[(package.Length + 1)..^10] : null;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    private static string? PythonVersion(string venv)
    {
        try
        {
            var line = File.ReadLines(Path.Combine(venv, "pyvenv.cfg"))
                .FirstOrDefault(line => line.StartsWith("version_info ", StringComparison.Ordinal) ||
                                        line.StartsWith("version ", StringComparison.Ordinal));
            return line?.Split('=', 2).Last().Trim();
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    [GeneratedRegex(@"\b\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?\b")]
    private static partial Regex VersionNumber();

    private static async Task<string?> ExecutableVersionAsync(string path, string? ollamaHost, CancellationToken cancellation)
    {
        if (!File.Exists(path)) return null;
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        deadline.CancelAfter(TimeSpan.FromSeconds(4));
        var start = new ProcessStartInfo(path, "--version")
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
        if (ollamaHost is not null) start.Environment["OLLAMA_HOST"] = ollamaHost;
        try
        {
            using var process = Process.Start(start);
            if (process is null) return null;
            try
            {
                var output = process.StandardOutput.ReadToEndAsync(deadline.Token);
                var error = process.StandardError.ReadToEndAsync(deadline.Token);
                await Task.WhenAll(output, error, process.WaitForExitAsync(deadline.Token)).ConfigureAwait(false);
                var version = VersionNumber().Match(output.Result + "\n" + error.Result);
                return version.Success ? version.Value : null;
            }
            catch (OperationCanceledException)
            {
                try { if (!process.HasExited) process.Kill(); }
                catch (InvalidOperationException) { }
                catch (Win32Exception) { }
                cancellation.ThrowIfCancellationRequested();
                return null;
            }
        }
        catch (Win32Exception) { return null; }
        catch (IOException) { return null; }
    }

    private static string CodexActivity(string executable)
    {
        var processes = Process.GetProcessesByName(Path.GetFileNameWithoutExtension(executable));
        try
        {
            foreach (var process in processes)
            {
                try
                {
                    if (string.Equals(process.MainModule?.FileName, executable, StringComparison.OrdinalIgnoreCase))
                        return Running;
                }
                catch (Win32Exception) { }
                catch (InvalidOperationException) { }
            }
            return "閒置 · 有任務時啟動";
        }
        finally { foreach (var process in processes) process.Dispose(); }
    }

    internal static EnvironmentModel[]? ReadModels(string folder, CancellationToken cancellation)
    {
        var manifests = Path.Combine(folder, "manifests");
        try
        {
            var models = new List<EnvironmentModel>();
            var options = new EnumerationOptions { RecurseSubdirectories = true, IgnoreInaccessible = false };
            foreach (var path in Directory.EnumerateFiles(manifests, "*", options))
            {
                cancellation.ThrowIfCancellationRequested();
                var parts = Path.GetRelativePath(manifests, path).Split(Path.DirectorySeparatorChar);
                if (parts.Length < 4) continue;
                var start = parts[0] == "registry.ollama.ai" ? parts[1] == "library" ? 2 : 1 : 0;
                var name = string.Join('/', parts[start..^1]) + ":" + parts[^1];
                models.Add(ReadManifest(path, folder, name));
            }
            return models.OrderBy(model => model.Name, StringComparer.OrdinalIgnoreCase).ToArray();
        }
        catch (DirectoryNotFoundException) { return []; }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    private static EnvironmentModel ReadManifest(string path, string folder, string name)
    {
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllBytes(path));
            var root = document.RootElement;
            var layers = root.GetProperty("layers").EnumerateArray().ToArray();
            if (layers.Length == 0) return new(name, 0, false);
            long bytes = 0;
            foreach (var item in layers.Prepend(root.GetProperty("config")))
            {
                var digest = String(item, "digest");
                if (digest is null || !digest.StartsWith("sha256:", StringComparison.Ordinal) || digest.Length != 71 ||
                    !digest.AsSpan(7).ToString().All(Uri.IsHexDigit))
                    return new(name, 0, false);
                var blob = new FileInfo(Path.Combine(folder, "blobs", "sha256-" + digest[7..]));
                if (!blob.Exists || blob.Length != item.GetProperty("size").GetInt64()) return new(name, 0, false);
                bytes += blob.Length;
            }
            return new(name, bytes, true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException
                                      or KeyNotFoundException or InvalidOperationException or FormatException)
        {
            return new(name, 0, false);
        }
    }
}
