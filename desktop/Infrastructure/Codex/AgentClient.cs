using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace LocalAI.Infrastructure.Codex;

internal interface IAgentClient : IAsyncDisposable
{
    Task InitializeAsync(CancellationToken cancellation);
    Task<string> OpenThreadAsync(string workspace, string? resume, CancellationToken cancellation);
    Task<string> StartTurnAsync(string threadId, string prompt, CancellationToken cancellation);
    IAsyncEnumerable<JsonElement> Events(CancellationToken cancellation);
    Task ResolveApprovalAsync(JsonElement request, bool approved, string workspace, CancellationToken cancellation);
    Task InterruptAsync(string threadId, string turnId, CancellationToken cancellation);
}

internal sealed class AgentClient : IAgentClient
{
    private readonly Process process;
    private readonly WindowsJob job;
    private readonly JsonRpcStdio rpc;
    private readonly Task drainErrors;

    public AgentClient(string executable, string profile, string workspace)
    {
        var info = new ProcessStartInfo
        {
            FileName = executable,
            WorkingDirectory = workspace,
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (string argument in new[] { "app-server", "--listen", "stdio://" })
            info.ArgumentList.Add(argument);
        info.Environment["CODEX_HOME"] = profile;
        foreach (string key in new[] { "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL" })
            info.Environment.Remove(key);
        job = new WindowsJob();
        Process? child = null;
        try
        {
            child = Process.Start(info) ?? throw new InvalidOperationException("Codex App Server did not start.");
            job.Attach(child);
            process = child;
            rpc = new JsonRpcStdio(process.StandardOutput, process.StandardInput);
            drainErrors = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
        }
        catch
        {
            job.Dispose();
            if (child is not null && !child.HasExited) child.Kill(entireProcessTree: true);
            child?.Dispose();
            throw;
        }
    }

    public int ProcessId => process.Id;

    public async Task InitializeAsync(CancellationToken cancellation)
    {
        await rpc.RequestAsync("initialize", new
        {
            clientInfo = new { name = "local_ai", title = "Local AI", version = "1.5" },
            capabilities = new { experimentalApi = true }
        }, cancellation);
        await rpc.NotifyAsync("initialized", cancellation);
    }

    public Task<string> OpenThreadAsync(string workspace, string? resume, CancellationToken cancellation) =>
        OpenThreadAsync(workspace, resume, "on-request", cancellation);

    internal Task<string> OpenApprovalProbeThreadAsync(string workspace, CancellationToken cancellation) =>
        OpenThreadAsync(workspace, null, "untrusted", cancellation);

    private async Task<string> OpenThreadAsync(string workspace, string? resume, string approvalPolicy, CancellationToken cancellation)
    {
        var cwd = WorkspaceBoundary.RequireRoot(workspace);
        var options = new
        {
            cwd,
            approvalPolicy,
            approvalsReviewer = "user",
            permissions = CodexProfile.Permissions,
            runtimeWorkspaceRoots = new[] { cwd },
            modelProvider = CodexProfile.Provider
        };
        JsonElement result;
        if (resume is null)
            result = await rpc.RequestAsync("thread/start", options, cancellation);
        else
            result = await rpc.RequestAsync("thread/resume",
                new
                {
                    threadId = resume,
                    options.cwd,
                    options.approvalPolicy,
                    options.approvalsReviewer,
                    options.permissions,
                    options.runtimeWorkspaceRoots,
                    options.modelProvider,
                    excludeTurns = true
                },
                cancellation);
        var effectiveCwd = result.GetProperty("cwd").GetString();
        if (!WorkspaceBoundary.SamePath(cwd, effectiveCwd) ||
            result.GetProperty("approvalPolicy").GetString() != approvalPolicy ||
            result.GetProperty("activePermissionProfile").GetProperty("id").GetString() != CodexProfile.Permissions ||
            result.GetProperty("modelProvider").GetString() != CodexProfile.Provider)
            throw new InvalidOperationException("Codex did not configure the requested workspace and sandbox.");
        return result.GetProperty("thread").GetProperty("id").GetString()!;
    }

    public async Task<string> StartTurnAsync(string threadId, string prompt, CancellationToken cancellation)
    {
        var result = await rpc.RequestAsync("turn/start", new { threadId, input = new[] { new { type = "text", text = prompt } } }, cancellation);
        return result.GetProperty("turn").GetProperty("id").GetString()!;
    }

    public IAsyncEnumerable<JsonElement> Events(CancellationToken cancellation) => rpc.Events(cancellation);

    internal Task<JsonElement> ExecuteSandboxProbeAsync(string[] command, string workspace, CancellationToken cancellation) =>
        rpc.RequestAsync("command/exec", new
        {
            command,
            cwd = WorkspaceBoundary.RequireRoot(workspace),
            permissionProfile = CodexProfile.Permissions,
            timeoutMs = 8000
        }, cancellation);

    public Task ResolveApprovalAsync(JsonElement request, bool approved, string workspace, CancellationToken cancellation)
    {
        var id = request.GetProperty("id");
        var method = request.GetProperty("method").GetString();
        var parameters = request.GetProperty("params");
        if (method is not ("item/commandExecution/requestApproval" or "item/fileChange/requestApproval"))
            return rpc.RejectRequestAsync(id, cancellation);

        // The caller obtains a fresh human decision for the exact request.
        // Only a one-time command decision is ever sent to Codex.
        var accept = approved && ApprovalPolicy.IsScopedCommand(method, parameters, workspace);
        return rpc.RespondAsync(id, new { decision = accept ? "accept" : "decline" }, cancellation);
    }

    public async Task InterruptAsync(string threadId, string turnId, CancellationToken cancellation) =>
        await rpc.RequestAsync("turn/interrupt", new { threadId, turnId }, cancellation);

    public async ValueTask DisposeAsync()
    {
        try
        {
            if (!process.HasExited)
            {
                process.StandardInput.Close();
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
                try { await process.WaitForExitAsync(timeout.Token); }
                catch (OperationCanceledException) { job.Dispose(); }
            }
            job.Dispose();
            await process.WaitForExitAsync();
            await rpc.DisposeAsync();
            await drainErrors;
        }
        finally
        {
            job.Dispose();
            process.Dispose();
        }
    }
}
