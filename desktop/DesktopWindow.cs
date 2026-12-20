using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace LocalAI;

internal sealed partial class DesktopWindow : Form
{
    private readonly int WebPort;
    private readonly int ModelPort;
    private readonly int AgentPort;
    private readonly Uri AgentHome;
    private readonly Uri Home;
    private readonly bool isolated;
    private readonly string access = RandomNumberGenerator.GetHexString(48);
    private readonly string hostAccess = RandomNumberGenerator.GetHexString(48);
    private static readonly HttpClient desktopHttp = new(new HttpClientHandler { UseProxy = false });
    private readonly string backend = Path.Combine(AppContext.BaseDirectory, "backend");
    private readonly string runtime;
    private readonly string logPath;
    private readonly CancellationTokenSource lifetime = new();
    private readonly OllamaClient ollama;
    private readonly Panel chatPage = new() { Dock = DockStyle.Fill, Visible = false };
    private readonly WebView2 web = new() { Dock = DockStyle.Fill };
    private readonly object logLock = new();
    private OwnedProcess? modelServer;
    private OwnedProcess? assistant;
    private OwnedProcess? webUi;
    private readonly Button admissionStatus = new() { Text = "模型驗證", AutoSize = true };
    private readonly Button toolPermission = new() { Text = "工具權限", AutoSize = true };
    private CancellationTokenSource? operation;
    private Preferences preferences;
    private ModelChoice[] installedModels = [];
    private ModelChoice[] catalog = [];
    private ModelChoice[] displayedModels = [];
    private bool migrationPending;
    private bool closing;

    public DesktopWindow(bool isolated = false)
    {
        this.isolated = isolated;
        WebPort = isolated ? 13100 : 3100;
        ModelPort = isolated ? 13534 : 11534;
        AgentPort = isolated ? 13101 : 3101;
        AgentHome = new($"http://127.0.0.1:{AgentPort}/");
        Home = new($"http://127.0.0.1:{WebPort}/");
        ollama = new(ModelPort);
        runtime = Path.Combine(backend, ".runtime");
        migrationPending = !isolated && DesktopMigration.IsPending(runtime);
        if (!migrationPending) Directory.CreateDirectory(runtime);
        var logDirectory = Path.Combine(backend, "logs");
        Directory.CreateDirectory(logDirectory);
        logPath = Path.Combine(logDirectory, "desktop.log");
        preferences = migrationPending ? new() : ReadPreferences();
        Text = "Local AI";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Microsoft JhengHei UI", 10F);
        ForeColor = Ink;
        BackColor = Canvas;
        Size = new Size(1220, 780);
        MinimumSize = new Size(730, 570);
        StartPosition = FormStartPosition.CenterScreen;

        BuildSettingsPage();
        chatPage.Controls.Add(web);
        chatPage.Controls.Add(BuildChatHeader());
        Controls.Add(chatPage);
        Controls.Add(setupPage);
        models.Text = preferences.Model ?? string.Empty;
        UpdateModelChoices();
        UpdateFolders();
        SetControls(false);

        setup.Click += async (_, _) => await Perform(InstallAsync);
        download.Click += async (_, _) => await Perform(DownloadAsync);
        launch.Click += async (_, _) => await Perform(token => StartChatAsync(token, allowDownload: true));
        models.TextChanged += (_, _) => UpdateLaunchLabel();
        minimumSize.ValueChanged += (_, _) =>
        {
            if (models.SelectedIndex >= 0 && !MatchingModels().Any(item => item.Name.Equals(models.Text, StringComparison.OrdinalIgnoreCase)))
                models.Text = string.Empty;
            UpdateModelChoices();
        };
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
        admissionStatus.Click += async (_, _) => await Perform(ShowAdmissionAsync);
        toolPermission.Click += async (_, _) => await Perform(ChangeChatPermissionAsync);
        settings.Click += (_, _) => OpenSettings();
        environmentFromChat.Click += (_, _) => OpenSettings(SettingsSection.Environment);
        returnToChat.Click += (_, _) => ShowWebChat();
        returnFromEnvironment.Click += (_, _) => ShowWebChat();
        closeWebChat.Click += async (_, _) => await Perform(CloseWebChatAsync);
        Shown += async (_, _) =>
        {
            if (migrationPending) status.Text = "找到舊版資料。請關閉舊版，再按「移轉資料並準備」。";
            else if (Installed) await Perform(token => StartChatAsync(token));
            else status.Text = "請先安裝本機執行環境。";
        };
        FormClosing += (_, _) => StopOnClose();
    }

    private string OllamaExecutable => Path.Combine(runtime, "ollama", "ollama.exe");
    private bool CoreInstalled => File.Exists(OllamaExecutable);
    private bool Installed => File.Exists(Path.Combine(runtime, "desktop-setup-v1")) && CoreInstalled &&
        File.Exists(Path.Combine(backend, ".venv", "Scripts", "python.exe")) &&
        File.Exists(Path.Combine(runtime, "open-webui-venv", "Scripts", "python.exe"));

    private void SetControls(bool busy)
    {
        var webActive = assistant is not null;
        returnToChat.Visible = closeWebChat.Visible = webActive;
        returnFromEnvironment.Visible = webActive;
        returnToChat.Enabled = closeWebChat.Enabled = !busy;
        setup.Visible = migrationPending || !Installed;
        setup.Enabled = setup.Visible && !busy && !webActive;
        models.Enabled = workspaceButton.Enabled = storeButton.Enabled = settings.Enabled = !busy && !migrationPending;
        searchModels.Enabled = modelQuery.Enabled = models.Enabled;
        searchModels.BackColor = searchModels.Enabled ? Accent : DisabledSurface;
        searchModels.FlatAppearance.BorderColor = searchModels.Enabled ? Accent : Border;
        minimumSize.Enabled = models.Enabled;
        storeButton.Enabled &= !webActive;
        workspaceButton.Enabled &= !webActive;
        cancel.Visible = cancel.Enabled = busy;
        progress.Visible = busy;
        progress.Style = ProgressBarStyle.Marquee;
        setup.Text = migrationPending ? "移轉資料並準備" : "安裝執行環境";
        UpdateLaunchLabel();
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
        }
        status.Text = "正在從官方來源下載 Ollama、Codex 和 Python 元件。";
        using var process = StartProcess("Setup", showStages: true);
        if (await process.WaitAsync(cancellation) != 0)
            throw new InvalidOperationException("執行元件安裝失敗。請查看記錄檔後重試。");
        await StartChatAsync(cancellation);
    }

    private async Task<string[]> RefreshAsync(CancellationToken cancellation)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        deadline.CancelAfter(TimeSpan.FromSeconds(60));
        installedModels = await EnsureOllamaAsync(deadline.Token);
        UpdateModelChoices();
        status.Text = installedModels.Length == 0 ? "本機模型庫目前是空的。" : "";
        return installedModels.Select(model => model.Name).ToArray();
    }

    private async Task SearchModelsAsync(CancellationToken cancellation)
    {
        var query = modelQuery.Text.Trim();
        searchState.Text = "正在查詢 Ollama 模型庫…";
        try
        {
            catalog = await ModelSuggestions.SearchAsync(query, cancellation);
            searchState.Text = catalog.Length == 0 ? "沒有符合的線上模型。仍可輸入完整模型名稱。"
                : $"線上搜尋找到 {catalog.Length} 個模型。";
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            searchState.Text = "搜尋已取消。";
            throw;
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException)
        {
            Log($"Ollama model catalog unavailable: {error.Message}");
            catalog = ModelSuggestions.Filter(ModelSuggestions.Offline, query).ToArray();
            searchState.Text = "連不上 Ollama 模型庫，已顯示符合的離線建議。";
        }
        UpdateModelChoices();
    }

    private ModelChoice[] MatchingModels() => ModelSuggestions.SortChoices(installedModels, catalog, minimumSize.Value);

    private void UpdateModelChoices()
    {
        var selected = models.Text;
        var caret = models.SelectionStart;
        displayedModels = MatchingModels();
        UpdateCatalogSummary();
        models.BeginUpdate();
        try
        {
            models.Items.Clear();
            models.Items.AddRange(displayedModels.Select(model => model.Name).ToArray());
            models.Text = string.IsNullOrWhiteSpace(selected) && minimumSize.Value == 0
                ? installedModels.FirstOrDefault()?.Name ?? string.Empty : selected;
            models.SelectionStart = Math.Min(caret, models.Text.Length);
        }
        finally { models.EndUpdate(); }
        UpdateLaunchLabel();
    }

    private void UpdateLaunchLabel()
    {
        var entered = models.Text.Trim();
        var model = entered.Contains(':') ? entered : entered + ":latest";
        launch.Text = entered.Length > 0 && !IsInstalledModel(model) ? "下載並開啟對話" : "開啟對話";
        launch.Enabled = models.Enabled && Installed && assistant is null && entered.Length > 0;
        launch.BackColor = launch.Enabled ? Accent : DisabledSurface;
        launch.FlatAppearance.BorderColor = launch.Enabled ? Accent : Border;
        download.Enabled = models.Enabled && CoreInstalled && entered.Length > 0 && !IsInstalledModel(model);
        UpdateSelectedModelHint(entered, model);
    }

    private bool IsInstalledModel(string model) =>
        installedModels.Any(item => item.Name.Equals(model, StringComparison.OrdinalIgnoreCase));

    private async Task<ModelChoice[]> EnsureOllamaAsync(CancellationToken cancellation)
    {
        if (modelServer is not null && !modelServer.HasExited)
            return await ollama.ReadInstalledModelsAsync(cancellation);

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
                try { return await ollama.ReadInstalledModelsAsync(cancellation); }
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
        if (MessageBox.Show(this, $"下載本機模型 {model}？", "下載模型", MessageBoxButtons.OKCancel) != DialogResult.OK)
            return;
        await PullModelAsync(model, cancellation);
        await StartChatAsync(cancellation, showChat: false);
        using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(AgentHome, "api/local-ai/desktop"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
        using var response = await desktopHttp.SendAsync(request, cancellation);
        response.EnsureSuccessStatusCode();
        status.Text = $"{model} 下載完成，已排入能力驗證。從「返回對話」查看進度。";
    }

    private async Task PullModelAsync(string model, CancellationToken cancellation)
    {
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
    }

    private async Task StartChatAsync(CancellationToken cancellation, bool allowDownload = false, bool showChat = true)
    {
        if (assistant is not null)
        {
            if (showChat && !environmentPage.Visible) ShowWebChat();
            return;
        }
        var installed = await RefreshAsync(cancellation);
        if (string.IsNullOrWhiteSpace(models.Text))
        {
            status.Text = "請先選擇或輸入模型名稱。";
            return;
        }
        var requested = OllamaClient.Normalize(models.Text);
        var model = installed.FirstOrDefault(name => name.Equals(requested, StringComparison.OrdinalIgnoreCase));
        if (model is null)
        {
            if (!allowDownload)
            {
                status.Text = "此模型尚未下載。按「下載並開啟對話」開始。";
                return;
            }
            await PullModelAsync(requested, cancellation);
            model = requested;
        }
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        deadline.CancelAfter(TimeSpan.FromMinutes(3));
        RequireAvailablePort(WebPort);
        RequireAvailablePort(AgentPort);
        Directory.CreateDirectory(WorkspaceFolder);
        status.Text = $"正在用 {model} 啟動本機助手…";
        await EnsureWebViewAsync(deadline.Token);

        assistant = StartProcess("Assistant", new()
        {
            ["LOCAL_AI_SELECTED_MODEL"] = model,
            ["LOCAL_AI_WORKSPACE"] = WorkspaceFolder,
            ["LOCAL_AI_WEB_PORT"] = AgentPort.ToString(),
            ["LOCAL_AI_DESKTOP_ACCESS"] = access,
            ["LOCAL_AI_DESKTOP_HOST"] = hostAccess
        });
        try
        {
            await WaitForBackendAsync(assistant, new Uri(AgentHome, "health"), deadline.Token);
            webUi = StartProcess("OpenWebUI", new()
            {
                ["LOCAL_AI_WEBUI_PORT"] = WebPort.ToString(),
                ["LOCAL_AI_AGENT_PORT"] = AgentPort.ToString(),
                ["LOCAL_AI_DESKTOP_ACCESS"] = access
            });
            await WaitForBackendAsync(webUi, new Uri(Home, "api/local-ai/health"), deadline.Token);
            preferences = preferences with { Model = model };
            SavePreferences();
            web.Source = Home;
            Text = $"Local AI · {model}";
            status.Text = "";
            if (showChat && !environmentPage.Visible) ShowWebChat();
            else if (environmentPage.Visible) await RefreshEnvironmentAsync();
        }
        catch
        {
            webUi?.Dispose();
            webUi = null;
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
        var options = isolated ? new CoreWebView2EnvironmentOptions("--remote-debugging-port=19222") : null;
        var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: Path.Combine(runtime, "webview"), options: options);
        await web.EnsureCoreWebView2Async(environment);
        cancellation.ThrowIfCancellationRequested();
        var browser = web.CoreWebView2 ?? throw new InvalidOperationException("WebView2 未能初始化。");
        // The bundled WebUI chunks keep their upstream names even when Local AI patches them.
        var cacheVersionPath = Path.Combine(runtime, "webview-frontend-version");
        var version = Application.ProductVersion;
        if (!File.Exists(cacheVersionPath) || File.ReadAllText(cacheVersionPath) != version)
        {
            await browser.Profile.ClearBrowsingDataAsync(CoreWebView2BrowsingDataKinds.DiskCache);
            cancellation.ThrowIfCancellationRequested();
            File.WriteAllText(cacheVersionPath, version);
        }
        browser.NavigationStarting += (_, args) =>
        {
            if (args.Uri == "about:blank" || IsLocal(args.Uri)) return;
            args.Cancel = true;
            if (args.IsUserInitiated) OpenInChrome(args.Uri);
        };
        browser.SourceChanged += (_, _) => toolPermission.Text = "工具權限";
        browser.NewWindowRequested += (_, args) =>
        {
            args.Handled = true;
            if (IsLocal(args.Uri)) browser.Navigate(args.Uri);
            else if (args.IsUserInitiated) OpenInChrome(args.Uri);
        };

    }

    private async Task ShowAdmissionAsync(CancellationToken cancellation)
    {
        using var dialog = new Form
        {
            Text = "模型驗證",
            Width = 640,
            Height = 420,
            StartPosition = FormStartPosition.CenterParent,
            MinimizeBox = false,
            MaximizeBox = false
        };
        var model = new ComboBox
        {
            Dock = DockStyle.Top,
            DropDownStyle = ComboBoxStyle.DropDownList,
            AccessibleName = "已下載的模型"
        };
        var details = new TextBox
        {
            Dock = DockStyle.Fill,
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Vertical,
            AccessibleName = "模型驗證進度與原因"
        };
        var controls = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 45 };
        dialog.Controls.Add(details);
        dialog.Controls.Add(model);
        dialog.Controls.Add(controls);
        var entries = new Dictionary<string, string>();

        async Task RefreshAsync()
        {
            var selected = model.SelectedItem as string;
            using var request = new HttpRequestMessage(HttpMethod.Get, new Uri(AgentHome, "api/local-ai/desktop"));
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
            using var response = await desktopHttp.SendAsync(request, cancellation);
            response.EnsureSuccessStatusCode();
            using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync(cancellation));
            entries.Clear();
            foreach (var item in document.RootElement.GetProperty("admission").GetProperty("models").EnumerateArray())
            {
                var name = item.GetProperty("name").GetString()!;
                var reason = item.TryGetProperty("reason", out var message) ? message.GetString() : "等待能力驗證";
                var label = item.GetProperty("status").GetString();
                var paused = item.TryGetProperty("paused", out var isPaused) && isPaused.GetBoolean();
                entries[name] = $"{label}{(paused ? " · 已暫停" : "")}\n{reason}";
            }
            model.Items.Clear();
            model.Items.AddRange(entries.Keys.ToArray());
            if (selected is not null && entries.ContainsKey(selected)) model.SelectedItem = selected;
            else if (model.Items.Count != 0) model.SelectedIndex = 0;
            else details.Text = "沒有可驗證的本機模型。";
        }

        model.SelectedIndexChanged += (_, _) =>
        {
            if (model.SelectedItem is string selected) details.Text = entries[selected];
        };
        foreach (var (action, label) in new[] { ("refresh", "更新狀態"), ("retry", "重新驗證"),
                                               ("pause", "暫停"), ("resume", "繼續"), ("cancel", "取消驗證") })
        {
            var button = new Button { Text = label, AutoSize = true };
            controls.Controls.Add(button);
            button.Click += async (_, _) =>
            {
                controls.Enabled = false;
                try
                {
                    if (action != "refresh" && model.SelectedItem is string name)
                    {
                        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(AgentHome, "api/local-ai/desktop/models/control"));
                        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
                        request.Content = new StringContent(JsonSerializer.Serialize(new { model = name, action }), Encoding.UTF8, "application/json");
                        using var response = await desktopHttp.SendAsync(request, cancellation);
                        response.EnsureSuccessStatusCode();
                    }
                    if (!dialog.IsDisposed) await RefreshAsync();
                }
                catch (Exception error) when (error is HttpRequestException or JsonException or OperationCanceledException)
                {
                    if (!dialog.IsDisposed) details.Text = "暫時無法取得驗證狀態。";
                }
                finally { if (!dialog.IsDisposed) controls.Enabled = true; }
            };
        }
        await RefreshAsync();
        dialog.ShowDialog(this);
    }

    private static async Task WaitForBackendAsync(OwnedProcess process, Uri health, CancellationToken cancellation)
    {
        while (true)
        {
            cancellation.ThrowIfCancellationRequested();
            if (process.HasExited) throw new InvalidOperationException("本機服務啟動失敗。請查看記錄檔。");
            try
            {
                using var response = await desktopHttp.GetAsync(health, cancellation);
                if (response.IsSuccessStatusCode) return;
            }
            catch (HttpRequestException) { }
            await Task.Delay(250, cancellation);
        }
    }

    private async Task ChangeChatPermissionAsync(CancellationToken cancellation)
    {
        if (web.CoreWebView2 is null || !IsLocal(web.Source.AbsoluteUri) ||
            !web.Source.AbsolutePath.StartsWith("/c/", StringComparison.Ordinal))
        {
            MessageBox.Show(this, "先開啟已儲存的 Open WebUI 對話。", "工具權限");
            return;
        }
        var original = web.Source;
        var expression = """
            (async () => {
              const chat = new URL(location.href).pathname.split('/')[2];
              const token = localStorage.getItem('token');
              const response = await fetch('/api/local-ai/session/' + encodeURIComponent(chat),
                 { headers: token ? { Authorization: 'Bearer ' + token } : {} });
              return response.ok ? (await response.json()).session : null;
            })()
            """;
        var lookup = await web.CoreWebView2.CallDevToolsProtocolMethodAsync("Runtime.evaluate",
            JsonSerializer.Serialize(new { expression, awaitPromise = true, returnByValue = true }));
        using var result = JsonDocument.Parse(lookup);
        if (web.Source != original || !result.RootElement.TryGetProperty("result", out var value) ||
            !value.TryGetProperty("value", out var id) || id.ValueKind != JsonValueKind.String ||
            !Guid.TryParse(id.GetString(), out var session))
            throw new InvalidOperationException("無法驗證這個 Open WebUI 對話。");
        using var current = new HttpRequestMessage(HttpMethod.Get, new Uri(AgentHome, $"api/local-ai/desktop/{session}/history"));
        current.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
        using var state = await desktopHttp.SendAsync(current, cancellation);
        state.EnsureSuccessStatusCode();
        using var data = JsonDocument.Parse(await state.Content.ReadAsStringAsync(cancellation));
        var full = !data.RootElement.GetProperty("full").GetBoolean();
        var text = full ? "允許目前這個對話直接執行本機操作？" : "恢復一般授權並停止目前執行中的工作？";
        if (MessageBox.Show(this, text, "工具權限", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes ||
            web.Source != original) return;
        using var request = new HttpRequestMessage(HttpMethod.Post, new Uri(AgentHome, $"api/local-ai/desktop/{session}/permission"));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", hostAccess);
        request.Content = new StringContent(JsonSerializer.Serialize(new { full }), Encoding.UTF8, "application/json");
        using var response = await desktopHttp.SendAsync(request, cancellation);
        response.EnsureSuccessStatusCode();
        toolPermission.Text = full ? "工具權限 · 完全授權" : "工具權限 · 一般授權";
    }

    private bool IsLocal(string url) => Uri.TryCreate(url, UriKind.Absolute, out var uri) &&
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

    private void OpenSettings(SettingsSection section = SettingsSection.Models)
    {
        chatPage.Hide();
        setupPage.Show();
        ShowSettingsSection(section);
        if (section == SettingsSection.Models)
        {
            status.Text = "返回對話可繼續目前工作。切換模型前請先結束對話。";
            returnToChat.Focus();
        }
    }

    private void ShowWebChat()
    {
        if (assistant is null) return;
        setupPage.Hide();
        chatPage.Show();
        web.Focus();
    }

    private async Task CloseWebChatAsync(CancellationToken cancellation)
    {
        web.Source = new Uri("about:blank");
        if (webUi is not null)
        {
            using var process = webUi;
            webUi = null;
            await process.StopAsync();
        }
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

    private void UpdateFolders()
    {
        workspacePath.Text = WorkspaceFolder;
        modelPath.Text = ModelFolder;
        pathTips.SetToolTip(workspacePath, WorkspaceFolder);
        pathTips.SetToolTip(modelPath, ModelFolder);
    }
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
        options.TryAdd("LOCAL_AI_WEB_PORT", WebPort.ToString());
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
        webUi?.Dispose();
        assistant?.Dispose();
        modelServer?.Dispose();
        ollama.Dispose();
    }

    private sealed record Preferences(string? Model = null, string? ModelFolder = null, string? Workspace = null);
}
