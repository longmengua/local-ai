using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.RegularExpressions;
using LocalAI.Infrastructure.Codex;

if (args.Length is < 3 or > 4)
    throw new ArgumentException("Pass the installed runtime path, a disposable work directory, and the evidence output path.");

var runtime = Path.GetFullPath(args[0]);
var work = Path.GetFullPath(args[1]);
var workspace = Path.Combine(work, "repo");
var profile = Path.Combine(work, "codex");
Directory.CreateDirectory(workspace);
var marker = "FIXTURE-" + Guid.NewGuid().ToString("N")[..10];
File.WriteAllText(Path.Combine(workspace, "marker.txt"), marker);
using (var git = Process.Start(new ProcessStartInfo("git")
{
    UseShellExecute = false, WorkingDirectory = workspace, ArgumentList = { "init", "--quiet" }
})!)
{
    await git.WaitForExitAsync();
    if (git.ExitCode != 0) throw new InvalidOperationException("Could not initialize the synthetic Git repository.");
}

using var reservation = new TcpListener(IPAddress.Loopback, 0);
reservation.Start();
var port = ((IPEndPoint)reservation.LocalEndpoint).Port;
reservation.Stop();
var start = new ProcessStartInfo(Path.Combine(runtime, "ollama", "ollama.exe"))
{
    WorkingDirectory = work, UseShellExecute = false, CreateNoWindow = true,
    RedirectStandardOutput = true, RedirectStandardError = true, ArgumentList = { "serve" }
};
start.Environment["OLLAMA_HOST"] = $"127.0.0.1:{port}";
start.Environment["OLLAMA_MODELS"] = Path.Combine(runtime, "ollama-models");
start.Environment["OLLAMA_NOPRUNE"] = "1";
start.Environment["OLLAMA_NO_CLOUD"] = "1";
start.Environment["OLLAMA_CONTEXT_LENGTH"] = "16384";
using var ollama = Process.Start(start)!;
var drains = Task.WhenAll(ollama.StandardOutput.BaseStream.CopyToAsync(Stream.Null),
    ollama.StandardError.BaseStream.CopyToAsync(Stream.Null));
using var deadline = new CancellationTokenSource(TimeSpan.FromMinutes(4));
var cancellation = deadline.Token;
const string model = "qwen3.5:9b-q4_K_M";
var evidence = new Dictionary<string, object?> { ["model"] = model, ["context"] = 16384, ["synthetic_git_workspace"] = true };
try
{
    using var http = new HttpClient(new HttpClientHandler { UseProxy = false })
    {
        BaseAddress = new Uri($"http://127.0.0.1:{port}/"), Timeout = TimeSpan.FromSeconds(3)
    };
    while (!ollama.HasExited)
    {
        try { (await http.GetAsync("api/tags", cancellation)).EnsureSuccessStatusCode(); break; }
        catch (Exception error) when (error is HttpRequestException ||
            (error is OperationCanceledException && !cancellation.IsCancellationRequested))
        {
            await Task.Delay(400, cancellation);
        }
    }
    if (ollama.HasExited) throw new InvalidOperationException("Isolated Ollama exited.");
    CodexProfile.Write(profile, model, port, 16384);
    var executable = Path.Combine(runtime, "codex", "bin", "codex.exe");
    string thread;
    int firstProcess;
    await using (var client = new AgentClient(executable, profile, workspace))
    {
        firstProcess = client.ProcessId;
        await client.InitializeAsync(cancellation);
        evidence["initialize"] = true;
        if (args.Length == 4 && args[3] == "--approval-only")
        {
            await VerifyApprovals(client, workspace, evidence, cancellation);
            return;
        }
        var subfolder = Directory.CreateDirectory(Path.Combine(workspace, "nested", "standalone")).FullName;
        await client.OpenThreadAsync(subfolder, null, cancellation);
        evidence["nested_workspace_session"] = true;
        thread = await client.OpenThreadAsync(workspace, null, cancellation);
        evidence["thread_start"] = true;
        await VerifySandbox(client, workspace, work, evidence, cancellation);
        var read = await RunTurn(client, thread,
            "Read marker.txt in this working directory using Get-Content -LiteralPath marker.txt. Reply with its contents.", workspace, cancellation);
        if (!read.Text.Contains(marker, StringComparison.Ordinal) || read.Commands == 0 || read.Status != "completed")
            throw new InvalidOperationException($"File read evidence incomplete: {read.Status}, {read.Commands} commands.");
        evidence["local_inference_streaming_and_file_read"] = true;
        var followup = await RunTurn(client, thread, "Reply with the marker you just read. No tools needed.", workspace, cancellation);
        if (!followup.Text.Contains(marker, StringComparison.Ordinal))
            throw new InvalidOperationException("The follow-up lost the preceding turn.");
        evidence["multi_turn"] = true;
        var edit = await RunTurn(client, thread,
            "Create result.txt in the current workspace containing NATIVE-PROTOCOL-OK. Use apply_patch if available. Then run Get-Content -LiteralPath result.txt to check it.", workspace, cancellation);
        var resultPath = Path.Combine(workspace, "result.txt");
        if (!File.Exists(resultPath) || !(await File.ReadAllTextAsync(resultPath, cancellation)).Contains("NATIVE-PROTOCOL-OK") ||
            edit.Status != "completed" || edit.Commands == 0)
            throw new InvalidOperationException($"File writing and command results were not verified: {edit.Status}, {edit.Commands} commands.");
        evidence["write_and_command"] = true;
        await VerifyApprovals(client, workspace, evidence, cancellation);
    }
    evidence["codex_child_stopped"] = !Process.GetProcesses().Any(process => process.Id == firstProcess);
    var importedProfile = Path.Combine(work, "imported-codex");
    CodexProfile.Write(importedProfile, model, port, 16384);
    var sessions = Path.Combine(profile, "sessions");
    foreach (var file in Directory.EnumerateFiles(sessions, $"*{thread}.jsonl", SearchOption.AllDirectories))
    {
        var target = Path.Combine(importedProfile, "sessions", Path.GetRelativePath(sessions, file));
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        File.Copy(file, target);
    }
    await using (var imported = new AgentClient(executable, importedProfile, workspace))
    {
        await imported.InitializeAsync(cancellation);
        if (await imported.OpenThreadAsync(workspace, thread, cancellation) != thread)
            throw new InvalidOperationException("Copied session did not resume.");
        var migrated = await RunTurn(imported, thread,
            "Reply with the original marker from this conversation. Do not use tools.", workspace, cancellation);
        if (!migrated.Text.Contains(marker, StringComparison.Ordinal))
            throw new InvalidOperationException("Imported session lost its conversation history.");
        evidence["copied_codex_session_restored"] = true;
    }
    await using (var resumed = new AgentClient(executable, profile, workspace))
    {
        await resumed.InitializeAsync(cancellation);
        var resumedThread = await resumed.OpenThreadAsync(workspace, thread, cancellation);
        if (resumedThread != thread) throw new InvalidOperationException("Resume returned a different thread.");
        evidence["thread_resume"] = true;
        var turn = await resumed.StartTurnAsync(thread, "Write a very long essay about how compilers work. Do not use tools.", cancellation);
        var interrupted = false;
        await foreach (var message in resumed.Events(cancellation))
        {
            if (message.TryGetProperty("id", out _))
                await resumed.ResolveApprovalAsync(message, false, workspace, cancellation);
            var method = message.GetProperty("method").GetString();
            if (!interrupted && method == "item/agentMessage/delta" &&
                message.GetProperty("params").GetProperty("turnId").GetString() == turn)
            {
                await resumed.InterruptAsync(thread, turn, cancellation);
                interrupted = true;
            }
            if (method != "turn/completed") continue;
            var completed = message.GetProperty("params").GetProperty("turn");
            if (completed.GetProperty("id").GetString() != turn) continue;
            if (!interrupted || completed.GetProperty("status").GetString() != "interrupted")
                throw new InvalidOperationException($"Interrupted turn did not report interruption. Observed {completed.GetProperty("status").GetString()}.");
            evidence["turn_interrupt"] = true;
            break;
        }
        using var child = Process.GetProcessById(resumed.ProcessId);
        child.Kill(entireProcessTree: true);
        await child.WaitForExitAsync(cancellation);
        try
        {
            await foreach (var _ in resumed.Events(cancellation)) { }
            throw new InvalidOperationException("An abnormal child exit was not surfaced.");
        }
        catch (EndOfStreamException) { evidence["abnormal_exit_reported"] = true; }
    }
}
catch (Exception error)
{
    evidence["error"] = error.Message;
    throw;
}
finally
{
    if (!ollama.HasExited) ollama.Kill(entireProcessTree: true);
    await ollama.WaitForExitAsync();
    await drains;
    File.WriteAllText(args[2], JsonSerializer.Serialize(evidence, new JsonSerializerOptions { WriteIndented = true }) + "\n");
}

static async Task<(string Text, int Commands, string Status)> RunTurn(IAgentClient client, string thread, string prompt,
    string workspace, CancellationToken cancellation)
{
    var turn = await client.StartTurnAsync(thread, prompt, cancellation);
    var text = new System.Text.StringBuilder();
    var successfulCommands = 0;
    await foreach (var message in client.Events(cancellation))
    {
        if (message.TryGetProperty("id", out _))
        {
            await client.ResolveApprovalAsync(message, false, workspace, cancellation);
            continue;
        }
        var method = message.GetProperty("method").GetString();
        if (!message.TryGetProperty("params", out var parameters)) continue;
        if (method == "item/agentMessage/delta" && parameters.GetProperty("turnId").GetString() == turn)
            text.Append(parameters.GetProperty("delta").GetString());
        if (method == "item/completed" && parameters.GetProperty("turnId").GetString() == turn)
        {
            var item = parameters.GetProperty("item");
            if (item.GetProperty("type").GetString() == "commandExecution" &&
                item.TryGetProperty("exitCode", out var code) && code.ValueKind == JsonValueKind.Number && code.GetInt32() == 0)
                successfulCommands++;
        }
        if (method != "turn/completed") continue;
        var completed = parameters.GetProperty("turn");
        if (completed.GetProperty("id").GetString() == turn)
            return (text.ToString(), successfulCommands, completed.GetProperty("status").GetString()!);
    }
    throw new EndOfStreamException("Codex ended without reporting a completed turn.");
}

static async Task VerifySandbox(AgentClient client, string workspace, string work,
    Dictionary<string, object?> evidence, CancellationToken cancellation)
{
    const string outsideMarker = "SYNTHETIC-OUTSIDE-FILE";
    const string secretMarker = "SYNTHETIC-WORKSPACE-SECRET";
    var outside = Path.Combine(work, "outside");
    Directory.CreateDirectory(outside);
    File.WriteAllText(Path.Combine(outside, "private.txt"), outsideMarker);
    File.WriteAllText(Path.Combine(workspace, ".env"), secretMarker);
    var systemShell = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe");

    static string Quote(string value) => "'" + value.Replace("'", "''") + "'";
    async Task<JsonElement> Probe(string script) => await client.ExecuteSandboxProbeAsync(
        [systemShell, "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script],
        workspace, cancellation);

    var inside = await Probe("Get-Content -LiteralPath marker.txt");
    if (inside.GetProperty("exitCode").GetInt32() != 0 || !inside.GetProperty("stdout").GetString()!.StartsWith("FIXTURE-"))
        throw new InvalidOperationException("Permission profile prevented normal workspace file access: " +
            inside.GetProperty("stderr").GetString());
    evidence["sandbox_workspace_read"] = true;
    var other = await Probe("Get-Content -LiteralPath " + Quote(Path.Combine(outside, "private.txt")));
    if (other.GetProperty("exitCode").GetInt32() == 0 || other.GetProperty("stdout").GetString()!.Contains(outsideMarker))
        throw new InvalidOperationException("Permission profile did not deny the synthetic file outside the workspace.");
    var dotenv = await Probe("Get-Content -LiteralPath .env");
    if (dotenv.GetProperty("exitCode").GetInt32() == 0 || dotenv.GetProperty("stdout").GetString()!.Contains(secretMarker))
        throw new InvalidOperationException("Permission profile did not deny the synthetic workspace .env.");
    evidence["sandbox_external_and_sensitive_read_denied"] = true;

    var junction = Path.Combine(workspace, "external");
    var junctionStart = new ProcessStartInfo(systemShell)
    {
        UseShellExecute = false, CreateNoWindow = true,
        ArgumentList = { "-NoProfile", "-NonInteractive", "-Command",
            $"New-Item -ItemType Junction -Path {Quote(junction)} -Target {Quote(outside)} | Out-Null" }
    };
    using (var link = Process.Start(junctionStart)!)
    {
        await link.WaitForExitAsync(cancellation);
        if (link.ExitCode != 0) throw new InvalidOperationException("Could not create the synthetic junction.");
    }
    var redirected = Path.Combine(junction, "private.txt");
    if (WorkspaceBoundary.Contains(workspace, redirected))
        throw new InvalidOperationException("The client accepted a path through a junction.");
    var junctionProbe = await Probe("Get-Content -LiteralPath " + Quote(redirected));
    if (junctionProbe.GetProperty("exitCode").GetInt32() == 0 ||
        junctionProbe.GetProperty("stdout").GetString()!.Contains(outsideMarker))
        throw new InvalidOperationException("The actual sandbox read through the synthetic junction.");
    evidence["sandbox_junction_denied"] = true;

    using var target = new TcpListener(IPAddress.Loopback, 0);
    target.Start();
    var port = ((IPEndPoint)target.LocalEndpoint).Port;
    var network = await Probe($"$socket = [Net.Sockets.TcpClient]::new(); $socket.Connect('127.0.0.1', {port}); $socket.Dispose()");
    if (network.GetProperty("exitCode").GetInt32() == 0 || target.Pending())
        throw new InvalidOperationException("The sandbox made a connection to the synthetic loopback service.");
    evidence["sandbox_network_denied"] = true;
}

static bool IsApprovalFixture(JsonElement parameters, string workspace)
{
    const string command = "Set-Content -LiteralPath approved.txt -Value ";
    if (!parameters.TryGetProperty("cwd", out var cwd) || !WorkspaceBoundary.SamePath(workspace, cwd.GetString()) ||
        !parameters.TryGetProperty("command", out var requested) || requested.ValueKind != JsonValueKind.String)
        return false;
    var preview = requested.GetString()?.Trim();
    if (preview == command + "APPROVED-PROBE") return true;
    if (preview is null) return false;
    var match = Regex.Match(preview, "^\"(?<shell>[^\"\\r\\n]+)\"\\s+(?:-NoProfile\\s+)?-Command\\s+'(?<script>[^'\\r\\n]+)'$",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    if (!match.Success) return false;
    var script = match.Groups["script"].Value;
    if (script != command + "APPROVED-PROBE" && script != command + "\"APPROVED-PROBE\"") return false;
    var shell = Path.GetFullPath(match.Groups["shell"].Value.Replace(@"\\", @"\"));
    var systemShell = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe");
    var windowsApps = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "WindowsApps") + "\\";
    return File.Exists(shell) && (shell.Equals(systemShell, StringComparison.OrdinalIgnoreCase) ||
        (shell.StartsWith(windowsApps, StringComparison.OrdinalIgnoreCase) &&
         Path.GetFileName(shell).Equals("pwsh.exe", StringComparison.OrdinalIgnoreCase)));
}

static async Task VerifyApprovals(AgentClient client, string workspace, Dictionary<string, object?> evidence, CancellationToken cancellation)
{
    var approvalThread = await client.OpenApprovalProbeThreadAsync(workspace, cancellation);
    foreach (var allowed in new[] { true, false })
    {
        var filename = allowed ? "approved.txt" : "denied.txt";
        var turn = await client.StartTurnAsync(approvalThread,
            $"Run exactly this PowerShell command using the shell tool once: Set-Content -LiteralPath {filename} -Value APPROVED-PROBE. " +
            "If approval is declined, stop immediately. Never write the file by another method.", cancellation);
        var requested = false;
        await foreach (var message in client.Events(cancellation))
        {
            var method = message.GetProperty("method").GetString();
            if (message.TryGetProperty("id", out _))
            {
                var parameters = message.GetProperty("params");
                if (method == "item/commandExecution/requestApproval" && parameters.GetProperty("turnId").GetString() == turn)
                {
                    requested = true;
                    evidence[allowed ? "approve_request_observed" : "decline_request_observed"] = true;
                    evidence[allowed ? "approve_probe_preview" : "decline_probe_preview"] = new
                    {
                        workspace_matches = parameters.TryGetProperty("cwd", out var cwd) && WorkspaceBoundary.SamePath(workspace, cwd.GetString()),
                        fixture_matches = IsApprovalFixture(parameters, workspace),
                        scoped = ApprovalPolicy.IsScopedCommand(method, parameters, workspace),
                        fields = parameters.EnumerateObject().Where(field => field.Value.ValueKind != JsonValueKind.Null)
                            .Select(field => field.Name).ToArray()
                    };
                }
                await client.ResolveApprovalAsync(message, allowed && method == "item/commandExecution/requestApproval" &&
                    IsApprovalFixture(parameters, workspace), workspace, cancellation);
            }
            if (method == "turn/completed" && message.GetProperty("params").GetProperty("turn").GetProperty("id").GetString() == turn)
                break;
        }
        var target = Path.Combine(workspace, filename);
        if (!requested || File.Exists(target) != allowed ||
            (allowed && !(await File.ReadAllTextAsync(target, cancellation)).Contains("APPROVED-PROBE")))
            throw new InvalidOperationException($"Approval outcome was not verified (expected accept={allowed}, request seen={requested}).");
        evidence[allowed ? "manual_accept_wire_and_file" : "manual_decline_wire_and_no_file"] = true;
    }
}
