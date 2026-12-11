using System.Diagnostics;
using System.Text;
using LocalAI.Infrastructure;

namespace LocalAI;

// The kernel stops every process in the job when the app closes its handle,
// including descendants of an already-exited PowerShell launcher.
internal sealed class OwnedProcess : IDisposable
{
    private readonly WindowsJob job = new();
    private readonly Process process;
    private readonly Task captureOutput;

    public OwnedProcess(string backend, string action, Dictionary<string, string> environment, Action<string> log)
        : this(PowerShellStart(backend, action, environment), log, waitAtGate: true) { }

    public OwnedProcess(ProcessStartInfo start, Action<string> log) : this(start, log, waitAtGate: false) { }

    private static ProcessStartInfo PowerShellStart(string backend, string action, Dictionary<string, string> environment)
    {
        var start = new ProcessStartInfo
        {
            FileName = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
            WorkingDirectory = backend,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        // PowerShell waits at the input gate until it belongs to the job.
        const string command = """
            [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
            $ErrorActionPreference = 'Stop'
            if ([Console]::ReadLine() -ne 'start') { exit 1 }
            & (Join-Path $env:LOCAL_AI_BACKEND 'Backend.ps1') -Action $env:LOCAL_AI_BACKEND_ACTION
            """;
        foreach (var arg in new[] { "-NoProfile", "-NoLogo", "-ExecutionPolicy", "RemoteSigned", "-EncodedCommand",
                     Convert.ToBase64String(Encoding.Unicode.GetBytes(command)) })
            start.ArgumentList.Add(arg);
        foreach (var (key, value) in environment)
            start.Environment[key] = value;
        start.Environment["LOCAL_AI_BACKEND"] = backend;
        start.Environment["LOCAL_AI_BACKEND_ACTION"] = action;
        return start;
    }

    private OwnedProcess(ProcessStartInfo start, Action<string> log, bool waitAtGate)
    {
        Process? child = null;
        try
        {
            child = Process.Start(start) ?? throw new InvalidOperationException("The local runtime did not start.");
            process = child;
            job.Attach(process);
            captureOutput = Task.WhenAll(ReadLines(process.StandardOutput, log), ReadLines(process.StandardError, log));
            if (waitAtGate)
            {
                process.StandardInput.WriteLine("start");
                process.StandardInput.Close();
            }
        }
        catch
        {
            // Closing stdin also releases an unassigned process blocked at the gate.
            job.Dispose();
            if (child is not null)
            {
                using (child)
                {
                    if (waitAtGate) child.StandardInput.Close();
                    else if (!child.HasExited) child.Kill(entireProcessTree: true);
                }
            }
            throw;
        }
    }

    private static async Task ReadLines(StreamReader reader, Action<string> log)
    {
        while (await reader.ReadLineAsync().ConfigureAwait(false) is { } line)
            log(line);
    }

    public bool HasExited => process.HasExited;

    public async Task<int> WaitAsync(CancellationToken cancellation, bool drainOutput = true)
    {
        await process.WaitForExitAsync(cancellation);
        // Service children may still hold the inherited output pipes after the launcher exits.
        if (drainOutput) await captureOutput.WaitAsync(cancellation);
        return process.ExitCode;
    }

    public Task StopAsync()
    {
        job.Dispose();
        return process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(8));
    }

    public void Dispose()
    {
        job.Dispose();
        process.Dispose();
    }

}
