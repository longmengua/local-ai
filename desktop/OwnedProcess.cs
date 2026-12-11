using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace LocalAI;

// The kernel stops every process in the job when the app closes its handle,
// including descendants of an already-exited PowerShell launcher.
internal sealed class OwnedProcess : IDisposable
{
    private readonly SafeFileHandle job = CreateJobObject(IntPtr.Zero, null);
    private readonly Process process;
    private readonly Task captureOutput;

    public OwnedProcess(string backend, string action, Dictionary<string, string> environment, Action<string> log)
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

        Process? child = null;
        try
        {
            var limits = new ExtendedLimit();
            limits.Basic.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if (job.IsInvalid || !SetInformationJobObject(job, 9, ref limits, (uint)Marshal.SizeOf<ExtendedLimit>()))
                throw new Win32Exception();
            child = Process.Start(start) ?? throw new InvalidOperationException("PowerShell did not start.");
            process = child;
            if (!AssignProcessToJobObject(job, process.Handle))
                throw new Win32Exception();
            captureOutput = Task.WhenAll(ReadLines(process.StandardOutput, log), ReadLines(process.StandardError, log));
            process.StandardInput.WriteLine("start");
            process.StandardInput.Close();
        }
        catch
        {
            // Closing stdin also releases an unassigned process blocked at the gate.
            child?.StandardInput.Close();
            child?.Dispose();
            job.Dispose();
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

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimit
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimit
    {
        public BasicLimit Basic;
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
        public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateJobObject(IntPtr attributes, string? name);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetInformationJobObject(SafeFileHandle job, int kind, ref ExtendedLimit limits, uint size);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, IntPtr process);
}
