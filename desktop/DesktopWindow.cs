using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using LocalAI.UI;
using LocalAI.Infrastructure.Storage;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace LocalAI;

internal sealed class DesktopWindow : Form
{
    private const int WebPort = 3100;
    private const int ModelPort = 11534;
    private const int AgentPort = 11541;
    private static readonly Uri Home = new($"http://127.0.0.1:{WebPort}/");
    private static readonly string[] Catalog = ["qwen3.5:9b", "qwen3:4b", "qwen2.5-coder:7b"];
    private readonly string backend = Path.Combine(AppContext.BaseDirectory, "backend");
    private readonly string runtime;
    private readonly string logPath;
    private readonly CancellationTokenSource lifetime = new();
    private readonly OllamaClient ollama = new(ModelPort);
    private readonly ComboBox models = new() { Width = 385, AccessibleName = "Ollama 模型" };
    private readonly Label status = new() { AutoSize = true, MaximumSize = new Size(660, 0) };
    private readonly Label folders = new() { AutoSize = true, MaximumSize = new Size(660, 0) };
    private readonly ProgressBar progress = new() { Width = 410, Visible = false };
    private readonly Button setup = ButtonFor("安裝執行元件");
    private readonly Button download = ButtonFor("下載模型");
    private readonly Button launch = ButtonFor("舊版聊天室");
    private readonly Button native = ButtonFor("開啟 Local AI", true);
    private readonly Button returnToChat = ButtonFor("返回聊天室", true);
    private readonly Button closeLegacyChat = ButtonFor("結束舊版聊天室");
    private readonly Button cancel = ButtonFor("取消");
    private readonly Button workspaceButton = ButtonFor("選擇工作區");
    private readonly Button storeButton = ButtonFor("選擇模型資料夾");
    private readonly Button settings = ButtonFor("模型設定");
    private readonly CheckBox chatOnly = new() { Text = "只聊天", AutoSize = true };
    private readonly FlowLayoutPanel setupPage = new() { Dock = DockStyle.Fill, AutoScroll = true, FlowDirection = FlowDirection.TopDown, WrapContents = false, Padding = new Padding(35, 28, 35, 20) };
    private readonly Panel chatPage = new() { Dock = DockStyle.Fill, Visible = false };
    private readonly WebView2 web = new() { Dock = DockStyle.Fill };
    private readonly object logLock = new();
    private OwnedProcess? modelServer;
    private OwnedProcess? assistant;
    private CancellationTokenSource? operation;
    private Preferences preferences;
    private bool migrationPending;
    private bool closing;

    public DesktopWindow()
    {
        runtime = Path.Combine(backend, ".runtime");
        migrationPending = DesktopMigration.IsPending(runtime);
        if (!migrationPending) Directory.CreateDirectory(runtime);
        var logDirectory = Path.Combine(backend, "logs");
        Directory.CreateDirectory(logDirectory);
        logPath = Path.Combine(logDirectory, "desktop.log");
        preferences = migrationPending ? new() : ReadPreferences();
        Text = "Local AI";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Microsoft JhengHei UI", 10F);
        ForeColor = Color.FromArgb(23, 43, 54);
        BackColor = Color.FromArgb(246, 250, 250);
        Size = new Size(1000, 720);
        MinimumSize = new Size(730, 570);
        StartPosition = FormStartPosition.CenterScreen;

        var title = new Label { Text = "Local AI", AutoSize = true, Font = new Font(Font.FontFamily, 24F, FontStyle.Bold) };
        var heading = new Label { Text = "選擇 Ollama 模型", AutoSize = true, Margin = new Padding(3, 24, 3, 4) };
        var library = ButtonFor("Ollama 模型庫 ↗");
        var logs = ButtonFor("查看記錄檔");
        library.Click += (_, _) => OpenInChrome("https://ollama.com/library");
        logs.Click += (_, _) =>
        {
            if (File.Exists(logPath)) Process.Start(new ProcessStartInfo("notepad.exe") { ArgumentList = { logPath } });
        };
        setupPage.Controls.AddRange([title, Row(returnToChat, closeLegacyChat), setup, heading, Row(models, library), Row(native, launch, download, chatOnly),
            Row(workspaceButton, storeButton), folders, Row(cancel, logs), progress, status]);
        var toolbar = Row(settings);
        toolbar.Dock = DockStyle.Top;
        chatPage.Controls.Add(web);
        chatPage.Controls.Add(toolbar);
        Controls.Add(chatPage);
        Controls.Add(setupPage);
        models.Items.AddRange(Catalog);
        models.Text = preferences.Model ?? string.Empty;
        UpdateFolders();
        SetControls(false);

        setup.Click += async (_, _) => await Perform(InstallAsync);
        download.Click += async (_, _) => await Perform(DownloadAsync);
        launch.Click += async (_, _) => await Perform(StartChatAsync);
        native.Click += async (_, _) => await Perform(OpenNativeAsync);
        cancel.Click += (_, _) => operation?.Cancel();
        workspaceButton.Click += (_, _) => ChooseFolder(false);
        storeButton.Click += async (_, _) =>
        {
            if (ChooseFolder(true) && Installed)
                await Perform(async ct =>
                {
                    await StopModelAsync();
                    await RefreshAsync(ct);
                });
        };
        settings.Click += (_, _) => OpenSettings();
        returnToChat.Click += (_, _) => ShowLegacyChat();
        closeLegacyChat.Click += async (_, _) => await Perform(CloseLegacyChatAsync);
        Shown += async (_, _) =>
        {
            if (migrationPending) status.Text = "找到舊版資料。請關閉舊版，再按「移轉資料並準備」。";
            else if (CoreInstalled) await Perform(ct => OpenNativeAsync(ct, exitOnClose: true));
            else status.Text = "選擇「開啟 Local AI」，即可安裝 Ollama 並選擇要下載的模型。";
        };
        FormClosing += (_, _) => StopOnClose();
    }

    private string OllamaExecutable => Path.Combine(runtime, "ollama", "ollama.exe");
    private bool CoreInstalled => File.Exists(OllamaExecutable);
    private bool Installed => File.Exists(Path.Combine(runtime, "desktop-setup-v1")) && CoreInstalled &&
        File.Exists(Path.Combine(runtime, "codex", "bin", "codex.exe")) &&
        File.Exists(Path.Combine(backend, ".venv", "Scripts", "python.exe")) &&
        File.Exists(Path.Combine(runtime, "open-terminal-venv", "Scripts", "open-terminal.exe")) &&
        File.Exists(Path.Combine(runtime, "open-webui-venv", "Scripts", "python.exe"));

    private static Button ButtonFor(string text, bool primary = false) => new()
    {
        Text = text,
        AutoSize = true,
        MinimumSize = new Size(92, 35),
        Padding = new Padding(10, 1, 10, 1),
        FlatStyle = FlatStyle.Flat,
        BackColor = primary ? Color.FromArgb(5, 103, 92) : Color.White,
        ForeColor = primary ? Color.White : Color.FromArgb(23, 43, 54)
    };

    private static FlowLayoutPanel Row(params Control[] controls)
    {
        var row = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 4) };
        row.Controls.AddRange(controls);
        return row;
    }

    private void SetControls(bool busy)
    {
        var legacyActive = assistant is not null;
        returnToChat.Visible = closeLegacyChat.Visible = legacyActive;
        returnToChat.Enabled = closeLegacyChat.Enabled = !busy;
        setup.Enabled = !busy && !legacyActive;
        models.Enabled = workspaceButton.Enabled = storeButton.Enabled = settings.Enabled = !busy && !migrationPending;
        native.Enabled = storeButton.Enabled && !legacyActive;
        storeButton.Enabled &= !legacyActive;
        workspaceButton.Enabled &= !legacyActive;
        launch.Enabled = chatOnly.Enabled = models.Enabled && Installed && !legacyActive;
        download.Enabled = models.Enabled && CoreInstalled;
        cancel.Enabled = busy;
        progress.Visible = busy;
        progress.Style = ProgressBarStyle.Marquee;
        setup.Text = migrationPending ? "移轉資料並準備" : Installed ? "修復舊版執行元件" : "安裝舊版執行元件";
    }

    private async Task Perform(Func<CancellationToken, Task> work)
    {
        if (operation is not null || closing) return;
        using var source = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        operation = source;
        SetControls(true);
        try { await work(source.Token); }
        catch (OperationCanceledException) when (source.IsCancellationRequested)
        {
            if (!closing) status.Text = "已取消。可以再次按下按鈕重試。";
        }
        catch (Exception error)
        {
            Log(error.ToString());
            if (!closing) status.Text = error.Message;
        }
        finally
        {
            operation = null;
            if (!closing) SetControls(false);
        }
    }

    private async Task InstallAsync(CancellationToken cancellation)
    {
        if (migrationPending)
        {
            var choice = MessageBox.Show(this,
                "將舊版模型、對話與設定複製到新版，並準備執行元件。舊資料會保留以供復原。\n\n請先關閉舊版 Local AI，再選「確定」。",
                "移轉 Local AI 資料", MessageBoxButtons.OKCancel, MessageBoxIcon.Question);
            if (choice != DialogResult.OK) return;

            status.Text = "正在複製舊版資料。所需時間取決於模型和聊天資料大小…";
            using var migration = StartProcess("Migrate");
            if (await migration.WaitAsync(cancellation) != 0)
                throw new InvalidOperationException("移轉失敗。請確認舊版已關閉，或按「查看記錄檔」查看原因。");

            migrationPending = false;
            preferences = ReadPreferences();
            models.Text = preferences.Model ?? string.Empty;
            UpdateFolders();
            await OpenNativeAsync(cancellation, exitOnClose: true);
            return;
        }
        status.Text = "正在從官方來源下載 Ollama、Codex 和 Python 元件。";
        using var process = StartProcess("Setup", showStages: true);
        if (await process.WaitAsync(cancellation) != 0)
            throw new InvalidOperationException("執行元件安裝失敗。請查看記錄檔後重試。");
        await RefreshAsync(cancellation);
    }

    private Task OpenNativeAsync(CancellationToken cancellation) => OpenNativeAsync(cancellation, exitOnClose: true);

    private async Task OpenNativeAsync(CancellationToken cancellation, bool exitOnClose)
    {
        if (!CoreInstalled)
        {
            if (MessageBox.Show(this, "安裝原生聊天所需的 Ollama？", "Local AI", MessageBoxButtons.OKCancel) != DialogResult.OK)
                return;
            await InstallModuleAsync("Core", cancellation);
        }
        var installed = await RefreshAsync(cancellation);
        var defaultModel = installed.FirstOrDefault(name => name.Equals(models.Text, StringComparison.OrdinalIgnoreCase)) ??
            installed.FirstOrDefault();
        var importWarning = false;
        if (defaultModel is not null && !File.Exists(Path.Combine(runtime, "native-history-import-v1")))
        {
            try
            {
                await Task.Run(() => LegacyConversationImporter.ImportAsync(runtime, defaultModel, installed, cancellation), cancellation);
                File.WriteAllText(Path.Combine(runtime, "native-history-import-v1"), "1");
            }
            catch (Exception error) when (error is IOException or InvalidDataException or JsonException or UnauthorizedAccessException)
            {
                Log(error.ToString());
                importWarning = true;
            }
        }
        using var window = new NativeChatWindow(ollama, runtime, ModelPort, installed,
            defaultModel, WorkspaceFolder,
            token => InstallModuleAsync("Codex", token));
        if (importWarning) MessageBox.Show(this, "部分舊對話無法匯入。來源資料已保留，可從舊版入口查看。", "Local AI");
        Hide();
        window.ShowDialog(this);
        if (window.CompatibilityRequested)
        {
            Show();
            status.Text = Installed ? "可以開啟舊版聊天室。" : "可選擇安裝舊版聊天室所需元件。";
        }
        else if (exitOnClose) Close();
        else Show();
    }

    private async Task InstallModuleAsync(string action, CancellationToken cancellation)
    {
        using var process = StartProcess(action, showStages: true);
        if (await process.WaitAsync(cancellation) != 0)
            throw new InvalidOperationException("執行元件安裝失敗。請查看記錄檔後重試。");
    }

    private async Task<string[]> RefreshAsync(CancellationToken cancellation)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        deadline.CancelAfter(TimeSpan.FromSeconds(60));
        var names = await EnsureOllamaAsync(deadline.Token);
        var selected = string.IsNullOrEmpty(models.Text) ? preferences.Model : models.Text;
        models.Items.Clear();
        models.Items.AddRange(names.Concat(Catalog).Distinct(StringComparer.OrdinalIgnoreCase).ToArray());
        models.Text = string.IsNullOrEmpty(selected) ? names.FirstOrDefault() ?? string.Empty : selected;
        status.Text = names.Length == 0 ? "目前沒有本機模型。選擇或輸入模型名稱，再按「下載模型」。" :
            $"已找到 {names.Length} 個本機模型。選好後可以直接開啟聊天。";
        return names;
    }

    private async Task<string[]> EnsureOllamaAsync(CancellationToken cancellation)
    {
        if (modelServer is not null && !modelServer.HasExited)
            return await ollama.InstalledAsync(cancellation);

        modelServer?.Dispose();
        RequireAvailablePort(ModelPort);
        Directory.CreateDirectory(ModelFolder);
        var start = new ProcessStartInfo(OllamaExecutable)
        {
            WorkingDirectory = runtime,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            ArgumentList = { "serve" }
        };
        start.Environment["OLLAMA_HOST"] = $"127.0.0.1:{ModelPort}";
        start.Environment["OLLAMA_MODELS"] = ModelFolder;
        start.Environment["OLLAMA_NO_CLOUD"] = "1";
        start.Environment["OLLAMA_CONTEXT_LENGTH"] = "16384";
        start.Environment["OLLAMA_NOPRUNE"] = "1";
        modelServer = new OwnedProcess(start, Log);
        try
        {
            while (!modelServer.HasExited)
            {
                try { return await ollama.InstalledAsync(cancellation); }
                catch (HttpRequestException) { await Task.Delay(550, cancellation); }
            }
            throw new InvalidOperationException("Ollama 未能啟動，請查看記錄檔。");
        }
        catch
        {
            await StopModelAsync();
            throw;
        }
    }

    private async Task DownloadAsync(CancellationToken cancellation)
    {
        var model = OllamaClient.Normalize(models.Text);
        var installed = await RefreshAsync(cancellation);
        if (installed.Contains(model, StringComparer.OrdinalIgnoreCase))
        {
            status.Text = $"{model} 已下載，可以直接開啟聊天。";
            return;
        }
        status.Text = $"正在下載 {model}…";
        await ollama.PullAsync(model, (stage, percent) =>
        {
            if (closing) return;
            progress.Style = percent.HasValue ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee;
            if (percent.HasValue) progress.Value = percent.Value;
            status.Text = percent.HasValue ? $"正在下載 {model} · 目前檔案 {percent.Value}%" : $"{model} · {stage}";
        }, cancellation);
        if (!(await RefreshAsync(cancellation)).Contains(model, StringComparer.OrdinalIgnoreCase))
            throw new InvalidOperationException("下載完成，但 Ollama 尚未列出該模型。");
        models.Text = model;
        status.Text = $"{model} 下載完成，可以開啟聊天。";
    }

    private async Task StartChatAsync(CancellationToken cancellation)
    {
        var requested = OllamaClient.Normalize(models.Text);
        var installed = await RefreshAsync(cancellation);
        var model = installed.FirstOrDefault(name => name.Equals(requested, StringComparison.OrdinalIgnoreCase))
            ?? throw new InvalidOperationException("此模型還沒下載。請先按「下載模型」。");
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        deadline.CancelAfter(TimeSpan.FromMinutes(3));
        var info = await ollama.InspectAsync(model, deadline.Token);
        var useAgent = info.Tools && !chatOnly.Checked;
        RequireAvailablePort(WebPort);
        if (useAgent) RequireAvailablePort(AgentPort);
        Directory.CreateDirectory(WorkspaceFolder);
        status.Text = useAgent ? $"正在用 {model} 啟動開發代理…" : $"正在用 {model} 啟動聊天…";
        await EnsureWebViewAsync(deadline.Token);

        assistant = StartProcess("Assistant", new()
        {
            ["LOCAL_AI_SELECTED_MODEL"] = model,
            ["LOCAL_AI_SELECTED_CONTEXT"] = info.Context.ToString(),
            ["LOCAL_AI_CHAT_ONLY"] = useAgent ? "0" : "1",
            ["LOCAL_AI_WORKSPACE"] = WorkspaceFolder
        });
        try
        {
            if (await assistant.WaitAsync(deadline.Token, drainOutput: false) != 0)
                throw new InvalidOperationException("聊天服務啟動失敗。請查看記錄檔。");
            preferences = preferences with { Model = model };
            SavePreferences();
            web.Source = Home;
            setupPage.Hide();
            chatPage.Show();
            Text = $"Local AI · {model}{(useAgent ? "" : "（聊天模式）")}";
        }
        catch
        {
            assistant.Dispose();
            assistant = null;
            throw;
        }
    }

    private async Task EnsureWebViewAsync(CancellationToken cancellation)
    {
        if (web.CoreWebView2 is not null) return;
        try { CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch (WebView2RuntimeNotFoundException)
        {
            status.Text = "正在安裝 Microsoft WebView2。若 Windows 顯示安裝提示，請在該視窗確認。";
            using var installer = StartProcess("WebView");
            if (await installer.WaitAsync(cancellation) != 0)
                throw new InvalidOperationException("Microsoft WebView2 安裝失敗。請查看記錄檔。");
        }
        var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: Path.Combine(runtime, "webview"));
        await web.EnsureCoreWebView2Async(environment);
        cancellation.ThrowIfCancellationRequested();
        var browser = web.CoreWebView2 ?? throw new InvalidOperationException("WebView2 未能初始化。");
        browser.NavigationStarting += (_, args) =>
        {
            if (args.Uri == "about:blank" || IsLocal(args.Uri)) return;
            args.Cancel = true;
            if (args.IsUserInitiated) OpenInChrome(args.Uri);
        };
        browser.NewWindowRequested += (_, args) =>
        {
            args.Handled = true;
            if (IsLocal(args.Uri)) browser.Navigate(args.Uri);
            else if (args.IsUserInitiated) OpenInChrome(args.Uri);
        };
    }

    private static bool IsLocal(string url) => Uri.TryCreate(url, UriKind.Absolute, out var uri) &&
        uri.Scheme == "http" && uri.Host == Home.Host && uri.Port == Home.Port;

    private void OpenInChrome(string url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) || uri.Scheme is not ("https" or "http")) return;
        var chrome = new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) }
            .Select(root => Path.Combine(root, "Google", "Chrome", "Application", "chrome.exe"))
            .FirstOrDefault(File.Exists);
        if (chrome is null)
        {
            MessageBox.Show(this, $"找不到 Google Chrome。\n{uri.AbsoluteUri}", "開啟連結");
            return;
        }
        Process.Start(new ProcessStartInfo(chrome) { ArgumentList = { uri.AbsoluteUri } });
    }

    private void OpenSettings()
    {
        chatPage.Hide();
        setupPage.Show();
        status.Text = "返回聊天室可繼續目前的對話。要套用新的舊版啟動設定時，可先結束聊天室。";
        returnToChat.Focus();
    }

    private void ShowLegacyChat()
    {
        if (assistant is null) return;
        setupPage.Hide();
        chatPage.Show();
        web.Focus();
    }

    private async Task CloseLegacyChatAsync(CancellationToken cancellation)
    {
        web.Source = new Uri("about:blank");
        web.Source = new Uri("about:blank");
        chatPage.Hide();
        setupPage.Show();
        Text = "Local AI";
        if (assistant is not null)
        {
            using var process = assistant;
            assistant = null;
            await process.StopAsync();
        }
        await RefreshAsync(cancellation);
    }

    private static void RequireAvailablePort(int port)
    {
        var listener = new TcpListener(IPAddress.Loopback, port) { ExclusiveAddressUse = true };
        try { listener.Start(); }
        catch (SocketException) { throw new InvalidOperationException($"本機連接埠 {port} 已被占用，請關閉占用的應用程式後重試。"); }
        finally { listener.Stop(); }
    }

    private string ModelFolder => preferences.ModelFolder ?? Path.Combine(runtime, "ollama-models");
    private string WorkspaceFolder => preferences.Workspace ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Local AI Projects");

    private bool ChooseFolder(bool modelFolder)
    {
        using var picker = new FolderBrowserDialog { SelectedPath = modelFolder ? ModelFolder : WorkspaceFolder };
        if (picker.ShowDialog(this) != DialogResult.OK) return false;
        preferences = modelFolder ? preferences with { ModelFolder = picker.SelectedPath } : preferences with { Workspace = picker.SelectedPath };
        SavePreferences();
        UpdateFolders();
        return true;
    }

    private void UpdateFolders() => folders.Text = $"工作區 · {WorkspaceFolder}\n模型資料夾 · {ModelFolder}";
    private string PreferencesPath => Path.Combine(runtime, "desktop-preferences.json");

    private Preferences ReadPreferences()
    {
        try { return JsonSerializer.Deserialize<Preferences>(File.ReadAllText(PreferencesPath)) ?? new(); }
        catch (FileNotFoundException) { return new(); }
        catch (JsonException) { return new(); }
    }

    private void SavePreferences()
    {
        File.WriteAllText(PreferencesPath + ".tmp", JsonSerializer.Serialize(preferences));
        File.Move(PreferencesPath + ".tmp", PreferencesPath, overwrite: true);
    }

    private OwnedProcess StartProcess(string action, Dictionary<string, string>? options = null, bool showStages = false)
    {
        options ??= new();
        options["LOCAL_AI_WEB_PORT"] = WebPort.ToString();
        options["LOCAL_AI_OLLAMA_PORT"] = ModelPort.ToString();
        options["LOCAL_AI_CODEX_PORT"] = AgentPort.ToString();
        options["OLLAMA_MODELS"] = ModelFolder;
        return new OwnedProcess(backend, action, options, line =>
        {
            Log(line);
            if (showStages && (line.StartsWith("Downloading ") || line.StartsWith("Extracting ") || line.StartsWith("Installing ")) && !closing)
                try { BeginInvoke(() => { if (!closing) status.Text = line; }); }
                catch (InvalidOperationException) { }
        });
    }

    private void Log(string line)
    {
        lock (logLock)
        {
            try { File.AppendAllText(logPath, $"{DateTimeOffset.Now:O} {line}{Environment.NewLine}"); }
            catch (IOException) { }
        }
    }

    private async Task StopModelAsync()
    {
        if (modelServer is null) return;
        using var process = modelServer;
        modelServer = null;
        await process.StopAsync();
    }

    private void StopOnClose()
    {
        closing = true;
        lifetime.Cancel();
        web.Dispose();
        assistant?.Dispose();
        modelServer?.Dispose();
        ollama.Dispose();
    }

    private sealed record Preferences(string? Model = null, string? ModelFolder = null, string? Workspace = null);
}
