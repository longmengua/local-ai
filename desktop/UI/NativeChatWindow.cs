using System.Diagnostics;
using System.Text;
using System.Text.Json;
using LocalAI.Infrastructure.Codex;
using LocalAI.Infrastructure.Storage;

namespace LocalAI.UI;

internal sealed partial class NativeChatWindow : Form
{
    private readonly OllamaClient models;
    private readonly string runtime;
    private readonly int port;
    private readonly Func<CancellationToken, Task> installCodex;
    private readonly ConversationStore storage;
    private readonly ComboBox model = new() { Width = 206, AccessibleName = "模型", FlatStyle = FlatStyle.Flat };
    private readonly CheckBox agent = new() { Text = "開發代理", AutoSize = true };
    private readonly Button workspaceButton = new() { Text = "選擇工作區", AutoSize = true };
    private readonly ListBox history = new() { Dock = DockStyle.Fill, DisplayMember = nameof(Conversation.Title), AccessibleName = "對話紀錄" };
    private readonly RichTextBox transcript = new() { ReadOnly = true, DetectUrls = false, BorderStyle = BorderStyle.None, AccessibleName = "對話內容" };
    private readonly TextBox activity = new() { Dock = DockStyle.Fill, ReadOnly = true, BorderStyle = BorderStyle.None, Multiline = true, ScrollBars = ScrollBars.Vertical, AccessibleName = "工具與差異" };
    private readonly TextBox prompt = new() { Dock = DockStyle.Fill, Multiline = true, BorderStyle = BorderStyle.None, AcceptsReturn = true, AccessibleName = "訊息" };
    private readonly Label status = new() { AutoEllipsis = true, AccessibleName = "操作狀態" };
    private readonly Label resources = new() { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleRight };
    private readonly Button send = new() { Text = "送出", AutoSize = true };
    private readonly Button stop = new() { Text = "停止", AutoSize = true, Enabled = false };
    private readonly System.Windows.Forms.Timer monitor = new() { Interval = 2500 };
    private readonly Font monospace = new("Consolas", 10F);
    private readonly MarkdownTranscript markdown;
    private Conversation? current;
    private string? workspace;
    private CancellationTokenSource? operation;
    private bool restoring, closing, sampling;
    private long previousSample;
    private TimeSpan previousCpu;
    public bool CompatibilityRequested { get; private set; }

    public NativeChatWindow(OllamaClient models, string runtime, int port, string[] installed, string? selectedModel,
        string? workspace, Func<CancellationToken, Task> installCodex)
    {
        this.models = models;
        this.runtime = runtime;
        this.port = port;
        this.workspace = workspace;
        this.installCodex = installCodex;
        storage = new ConversationStore(Path.Combine(runtime, "native-history"));
        Text = "Local AI";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Microsoft JhengHei UI", 10F);
        AutoScaleMode = AutoScaleMode.Dpi;
        markdown = new MarkdownTranscript(Font, monospace);
        var screen = Screen.FromPoint(Cursor.Position).WorkingArea;
        StartPosition = FormStartPosition.Manual;
        MinimumSize = new Size(780, 540);
        Size = new Size(Math.Min(1240, screen.Width - 24), Math.Min(790, screen.Height - 24));
        Location = new Point(screen.Left + (screen.Width - Width) / 2, screen.Top + (screen.Height - Height) / 2);
        model.Items.AddRange(installed);
        model.Text = selectedModel ?? installed.FirstOrDefault() ?? "";
        agent.Checked = workspace is not null && Directory.Exists(workspace) &&
            File.Exists(Path.Combine(runtime, "codex", "bin", "codex.exe"));
        BuildLayout();
        conversations.AddRange(storage.ReadAll(name => Note($"無法讀取對話 {name}")));
        RefreshHistory();
        agent.CheckedChanged += (_, _) => UpdateMode();
        workspaceButton.Click += (_, _) => SelectWorkspace();
        history.SelectedIndexChanged += (_, _) => SelectConversation();
        send.Click += async (_, _) => await Perform(SendAsync);
        stop.Click += (_, _) => operation?.Cancel();
        monitor.Tick += async (_, _) => await SampleAsync();
        FormClosing += (_, args) =>
        {
            if (operation is null) return;
            closing = args.Cancel = true;
            operation.Cancel();
        };
        FormClosed += (_, _) => { monitor.Dispose(); markdown.Dispose(); monospace.Dispose(); ReleaseLayout(); };
        ShowWorkspace();
        monitor.Start();
    }

    private void ShowWorkspace()
    {
        var name = workspace is null ? "" : Path.GetFileName(workspace);
        workspaceButton.Text = name.Length == 0 ? "選擇工作區" :
            "工作區 · " + (name.Length > 17 ? name[..17] + "…" : name);
        hints.SetToolTip(workspaceButton, workspace ?? "選擇開發代理可以操作的資料夾");
        UpdateMode();
    }

    private void SelectWorkspace()
    {
        using var picker = new FolderBrowserDialog { SelectedPath = workspace ?? "" };
        if (picker.ShowDialog(this) != DialogResult.OK) return;
        workspace = picker.SelectedPath;
        ShowWorkspace();
    }

    private void NewConversation()
    {
        current = null;
        prompt.Clear();
        history.ClearSelected();
        ClearActivity();
        RenderHistory();
        prompt.Focus();
    }

    private void SelectConversation()
    {
        if (restoring || history.SelectedItem is not Conversation item) return;
        restoring = true;
        current = item;
        model.Text = item.Model;
        workspace = item.Workspace ?? workspace;
        agent.Checked = item.Agent;
        restoring = false;
        ClearActivity();
        if (item.LastAgentRun is { } evidence) ShowEvidence(evidence);
        ShowWorkspace();
        RenderHistory();
    }

    private async Task Perform(Func<CancellationToken, Task> action)
    {
        if (operation is not null) return;
        using var source = new CancellationTokenSource();
        operation = source;
        SetBusy(true);
        try { await action(source.Token); }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { status.Text = "已停止"; }
        catch (Exception error)
        {
            status.Text = "操作失敗";
            Note(error.Message);
            if (!closing) ShowActivity(true);
        }
        finally
        {
            operation = null;
            SetBusy(false);
            if (closing) Close();
        }
    }

    private async Task DownloadAsync(CancellationToken cancellation)
    {
        var name = OllamaClient.Normalize(model.Text);
        if (!(await models.InstalledAsync(cancellation)).Contains(name, StringComparer.OrdinalIgnoreCase))
        {
            if (MessageBox.Show(this, $"下載模型 {name} 至本機？", "下載模型", MessageBoxButtons.OKCancel) != DialogResult.OK)
                return;
            await models.PullAsync(name, (_, percentage) => status.Text = percentage is int percent ? $"下載中 · {percent}%" : "下載中…", cancellation);
        }
        if (!model.Items.Contains(name)) model.Items.Add(name);
        model.Text = name;
        status.Text = "模型已安裝";
    }

    private async Task SendAsync(CancellationToken cancellation)
    {
        var text = prompt.Text.Trim();
        if (text.Length == 0) return;
        var name = OllamaClient.Normalize(model.Text);
        if (!(await models.InstalledAsync(cancellation)).Contains(name, StringComparer.OrdinalIgnoreCase))
            throw new InvalidOperationException("請先下載或選擇本機模型。");
        var root = agent.Checked
            ? WorkspaceBoundary.RequireRoot(workspace ?? throw new InvalidOperationException("請先選擇開發代理的工作區。"))
            : null;
        var executable = Path.Combine(runtime, "codex", "bin", "codex.exe");
        if (agent.Checked && !File.Exists(executable))
        {
            if (MessageBox.Show(this, "準備 Codex CLI 供開發代理使用？", "Local AI", MessageBoxButtons.OKCancel) != DialogResult.OK)
                return;
            status.Text = "正在準備 Codex CLI…";
            await installCodex(cancellation);
        }

        if (current is null || current.Model != name || current.Workspace != root || current.Agent != agent.Checked)
            current = new Conversation(Guid.NewGuid(), name, root, agent.Checked);
        var item = current;
        item.Messages.Add(new ChatMessage("user", text));
        await storage.SaveAsync(item);
        prompt.Clear();
        ClearActivity();
        RenderHistory();
        AppendSpeaker(false);
        var streamed = new StringBuilder();
        void Append(string delta)
        {
            streamed.Append(delta);
            transcript.AppendText(delta);
            transcript.ScrollToCaret();
        }
        status.Text = "正在生成…";
        try
        {
            if (item.Agent) await RunAgentAsync(item, executable, text, Append, cancellation);
            else await foreach (var chunk in models.ChatAsync(name, item.Messages, cancellation)) Append(chunk.Text);
            status.Text = "已完成回覆";
        }
        finally
        {
            if (streamed.Length > 0) item.Messages.Add(new ChatMessage("assistant", streamed.ToString()));
            await storage.SaveAsync(item);
            conversations.Remove(item);
            conversations.Insert(0, item);
            RefreshHistory();
            RenderHistory();
        }
    }

    private async Task RunAgentAsync(Conversation item, string executable, string promptText, Action<string> append, CancellationToken cancellation)
    {
        var (supported, context) = await models.InspectAsync(item.Model, cancellation);
        if (!supported) throw new InvalidOperationException("此模型沒有足夠的工具與上下文能力。");
        var profile = Path.Combine(runtime, "native-codex");
        CodexProfile.Write(profile, item.Model, port, context);
        await using var client = new AgentClient(executable, profile, item.Workspace!);
        await client.InitializeAsync(cancellation);
        var thread = await client.OpenThreadAsync(item.Workspace!, item.ThreadId, cancellation);
        item.ThreadId = thread;
        await storage.SaveAsync(item);
        var tools = new Dictionary<string, ToolEvidence>();
        var approvals = new List<string>();
        var diffObserved = false;
        var outcome = "未收到完成事件";
        var turn = await client.StartTurnAsync(thread, promptText, cancellation);
        try
        {
            await foreach (var message in client.Events(cancellation))
            {
                var method = message.GetProperty("method").GetString();
                if (!message.TryGetProperty("params", out var parameters)) continue;
                if (message.TryGetProperty("id", out _))
                {
                    var preview = ApprovalPolicy.PreviewForTurn(message, item.Workspace!, thread, turn);
                    var decision = preview is null
                        ? (Approved: false, Status: "已拒絕這項額外授權")
                        : CommandApprovalDialog.Request(this, preview, cancellation);
                    await client.ResolveApprovalAsync(message, decision.Approved, item.Workspace!, cancellation);
                    approvals.Add(decision.Status);
                    Note(decision.Status);
                    if (!decision.Approved)
                    {
                        outcome = decision.Status;
                        throw new InvalidOperationException(decision.Status + "，代理已停止本輪。");
                    }
                    continue;
                }
                if (Field(parameters, "turnId") != turn && method != "turn/completed") continue;
                if (method == "item/agentMessage/delta") append(Field(parameters, "delta"));
                else if (method is "item/started" or "item/completed")
                {
                    var tool = parameters.GetProperty("item");
                    ShowTool(tool, method == "item/completed");
                    var kind = Field(tool, "type");
                    if (kind is "commandExecution" or "fileChange")
                    {
                        int? exit = tool.TryGetProperty("exitCode", out var code) && code.ValueKind == JsonValueKind.Number &&
                            code.TryGetInt32(out var value) ? value : null;
                        tools[Field(tool, "id")] = new ToolEvidence(kind, Field(tool, "status"), exit);
                    }
                }
                else if (method == "turn/diff/updated")
                {
                    var diff = Field(parameters, "diff");
                    diffObserved |= diff.Length > 0;
                    if (diff.Length > 0) Note("Git 差異\n" + diff);
                }
                else if (method == "turn/completed" && Field(parameters.GetProperty("turn"), "id") == turn)
                {
                    var result = Field(parameters.GetProperty("turn"), "status");
                    outcome = result == "completed" ? "代理已完成本輪" : result;
                    if (result != "completed") throw new InvalidOperationException("代理結束狀態：" + result);
                    return;
                }
            }
            throw new EndOfStreamException("代理未回傳這輪的完成事件。");
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            outcome = "已取消";
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(2));
            try { await client.InterruptAsync(thread, turn, deadline.Token); }
            catch (Exception error) when (error is InvalidOperationException or IOException or OperationCanceledException)
            {
                Note("正在關閉代理程序以停止任務。");
            }
            throw;
        }
        finally
        {
            item.LastAgentRun = new AgentTurnEvidence(outcome, diffObserved, tools.Values.ToArray()) { Approvals = approvals };
            ShowEvidence(item.LastAgentRun);
        }
    }

    private void ShowEvidence(AgentTurnEvidence evidence) => Note(
        $"代理執行證據 · {evidence.Status}\n" +
        $"命令成功 {evidence.SuccessfulCommands} · 執行失敗或未確認 {evidence.UnverifiedCommands} · 檔案操作完成 {evidence.CompletedEdits}\n" +
        (evidence.ObservedDiff ? "已收到 Git 差異事件。" : "這輪沒有可用的 Git 差異。") +
        "任務預期結果需要另行核對。");

    private static string Field(JsonElement item, string key, string? otherwise = null) =>
        item.TryGetProperty(key, out var value) && value.ValueKind != JsonValueKind.Null ? value.ToString() :
        otherwise is not null ? Field(item, otherwise) : "";

    private void ShowTool(JsonElement item, bool completed)
    {
        var kind = Field(item, "type");
        if (kind is not ("commandExecution" or "fileChange")) return;
        var detail = kind == "fileChange" && item.TryGetProperty("changes", out var changes)
            ? string.Join("\n", changes.EnumerateArray().Select(change => Field(change, "path")))
            : Field(item, "command");
        var exit = Field(item, "exitCode");
        Note($"{(completed ? "結果" : "執行中")} · {kind} {Field(item, "status")}" +
            (exit.Length == 0 ? "" : $" · 結束碼 {exit}") + "\n" + detail);
    }

    private void Note(string text)
    {
        if (activity.TextLength > 32_000) activity.Clear();
        activity.AppendText(text + Environment.NewLine + Environment.NewLine);
        toolButton.Text = "工具與差異 •";
    }

    private void RenderHistory()
    {
        transcript.Clear();
        foreach (var message in current?.Messages ?? [])
        {
            AppendSpeaker(message.Role == "user");
            markdown.Append(transcript, message.Content);
            transcript.SelectionIndent = 0;
            transcript.SelectionFont = Font;
            transcript.AppendText("\n");
        }
        transcript.ScrollToCaret();
        ArrangeConversation();
    }

    private async Task SampleAsync()
    {
        if (sampling || closing) return;
        sampling = true;
        try
        {
            using var process = Process.GetCurrentProcess();
            var now = Stopwatch.GetTimestamp();
            var cpu = process.TotalProcessorTime;
            var usage = previousSample == 0 ? 0 :
                (cpu - previousCpu).TotalSeconds / Stopwatch.GetElapsedTime(previousSample, now).TotalSeconds / Environment.ProcessorCount * 100;
            previousCpu = cpu;
            previousSample = now;
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(1));
            var vram = await models.LoadedModelVramAsync(deadline.Token);
            if (!closing && !IsDisposed) resources.Text =
                $"App CPU {usage:0.0}% · App RAM {process.WorkingSet64 / 1048576} MiB · 模型 VRAM {vram / 1048576} MiB";
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
        {
            if (!closing && !IsDisposed) resources.Text = "資源用量暫時無法讀取";
        }
        finally { sampling = false; }
    }
}
