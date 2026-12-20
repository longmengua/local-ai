param([Parameter(Mandatory)][string]$Payload)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$request = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Payload)) | ConvertFrom-Json
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class LocalAIWindow {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
}
'@
$process = Get-Process -Id ([int]$request.pid)
$handle = $process.MainWindowHandle
if ($request.operation -eq 'list') {
    @{ verified = $handle -ne [IntPtr]::Zero; handle = $handle.ToInt64(); pid = $process.Id;
       title = $process.MainWindowTitle } | ConvertTo-Json -Compress
    exit
}
if ($handle -eq [IntPtr]::Zero -or $handle.ToInt64() -ne [long]$request.handle) { throw 'Target window changed' }
[uint32]$actual = 0
$null = [LocalAIWindow]::GetWindowThreadProcessId($handle, [ref]$actual)
if ($actual -ne $request.pid) { throw 'Target process changed' }
$window = [Windows.Automation.AutomationElement]::FromHandle($handle)
$condition = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::IsControlElementProperty, $true)
$nodes = $window.FindAll([Windows.Automation.TreeScope]::Descendants, $condition)
if ($request.operation -eq 'read') {
    $controls = foreach ($node in ($nodes | Select-Object -First 120)) {
        $current = $node.Current
        if ($current.ProcessId -ne $actual) { continue }
        $pattern = $null
        $value = if ($node.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
            if (!$current.IsPassword) { $pattern.Current.Value }
        } elseif ($node.TryGetCurrentPattern([Windows.Automation.TextPattern]::Pattern, [ref]$pattern) -and !$current.IsPassword) {
            $pattern.DocumentRange.GetText(4096)
        }
        @{ id = $current.AutomationId; name = $current.Name; type = $current.ControlType.ProgrammaticName; value = $value }
    }
    @{ verified = $true; title = $window.Current.Name; handle = $handle.ToInt64(); controls = @($controls) } |
        ConvertTo-Json -Depth 6 -Compress
    exit
}
if ($request.operation -eq 'focus') {
    $null = [LocalAIWindow]::SetForegroundWindow($handle)
    @{ verified = [LocalAIWindow]::GetForegroundWindow() -eq $handle; handle = $handle.ToInt64() } | ConvertTo-Json -Compress
    exit
}
if ([LocalAIWindow]::GetForegroundWindow() -ne $handle) { throw 'Focus is no longer on the requested window' }
$matches = @($nodes | Where-Object { $_.Current.ProcessId -eq $actual -and !$_.Current.IsPassword -and
    $_.Current.AutomationId -ceq $request.control_id -and $_.Current.IsEnabled -and !$_.Current.IsOffscreen })
if ($matches.Count -ne 1) { throw 'The control is not uniquely identifiable' }
$control = $matches[0]
$pattern = $null
if ($request.operation -eq 'fill') {
    if (!$control.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$pattern) -or $pattern.Current.IsReadOnly) {
        throw 'Control does not support writable UI Automation values'
    }
    if ([LocalAIWindow]::GetForegroundWindow() -ne $handle) { throw 'Focus changed before writing' }
    $pattern.SetValue([string]$request.value)
    @{ verified = $pattern.Current.Value -ceq $request.value; handle = $handle.ToInt64() } | ConvertTo-Json -Compress
} elseif ($request.operation -eq 'invoke') {
    if (!$control.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
        throw 'Control does not support UI Automation invocation'
    }
    if ([LocalAIWindow]::GetForegroundWindow() -ne $handle) { throw 'Focus changed before clicking' }
    $pattern.Invoke()
    # The request was sent. A fresh read is required to verify the application effect.
    @{ verified = $false; invoked = $true; handle = $handle.ToInt64() } | ConvertTo-Json -Compress
} else { throw 'Unknown operation' }
