using Microsoft.Web.WebView2.Core;

namespace LocalAI;

internal sealed partial class DesktopWindow
{
    private readonly FlowLayoutPanel environmentPage = ScrollPage();
    private readonly Button refreshEnvironment = Action("重新檢查");
    private readonly Button returnFromEnvironment = Action("返回對話", true);
    private readonly Label environmentSummary = Copy("正在檢查本機環境…");
    private readonly Label environmentChecked = Copy("");
    private readonly TableLayoutPanel environmentComponents = StatusGrid(40, 28, 32);
    private readonly TableLayoutPanel environmentModels = StatusGrid(54, 22, 24);
    private bool environmentRefreshing;

    private void BuildEnvironmentPage()
    {
        AddPageContent(environmentPage, Stack(
            PageHeader("環境狀態", "查看這台電腦的安裝與執行狀態。", Row(refreshEnvironment, returnFromEnvironment)),
            Card(Toolbar(environmentSummary, environmentChecked)),
            Card(Heading("元件與服務", 16), environmentComponents),
            Card(Heading("本機模型", 16), environmentModels)));
        refreshEnvironment.Click += async (_, _) => await RefreshEnvironmentAsync();
        environmentPage.VisibleChanged += async (_, _) =>
        {
            if (environmentPage.Visible) await RefreshEnvironmentAsync();
        };
    }

    private async Task RefreshEnvironmentAsync()
    {
        if (environmentRefreshing || closing) return;
        environmentRefreshing = true;
        refreshEnvironment.Enabled = false;
        environmentChecked.Text = "正在檢查…";
        try
        {
            string? webView;
            try { webView = CoreWebView2Environment.GetAvailableBrowserVersionString(); }
            catch (WebView2RuntimeNotFoundException) { webView = null; }

            var snapshot = await EnvironmentStatus.ReadAsync(backend, ModelFolder,
                Application.ProductVersion.Split('+')[0], webView, ModelPort, WebPort, AgentPort, lifetime.Token);
            if (closing) return;
            DrawEnvironment(snapshot);
            environmentChecked.Text = $"最後檢查 {DateTime.Now:HH:mm:ss}";
        }
        catch (OperationCanceledException) when (closing || lifetime.IsCancellationRequested) { }
        catch (Exception error)
        {
            if (!closing)
            {
                Log(error.ToString());
                environmentChecked.Text = "環境檢查未完成。請重新檢查。";
            }
        }
        finally
        {
            environmentRefreshing = false;
            if (!closing) refreshEnvironment.Enabled = true;
        }
    }

    private void DrawEnvironment(EnvironmentSnapshot snapshot)
    {
        var missing = snapshot.Components.Where(component => !component.Installed).Select(component => component.Name).ToList();
        var selected = models.Text.Trim();
        if (selected.Length > 0 && !selected.Contains(':')) selected += ":latest";
        if (snapshot.Models is { } inventory)
        {
            if (selected.Length > 0 && !inventory.Any(model => model.Complete && model.Name.Equals(selected, StringComparison.OrdinalIgnoreCase)))
                missing.Add($"模型 {selected}");
            else if (!inventory.Any(model => model.Complete))
                missing.Add("至少一個本機模型");
        }
        environmentSummary.ForeColor = missing.Count > 0 ? Amber : snapshot.Models is null ? Muted : Green;
        environmentSummary.Text = missing.Count > 0 ? "缺少：" + string.Join("、", missing)
            : snapshot.Models is null ? "元件已安裝，模型資料夾無法讀取。" : "必要元件與模型已安裝。";
        FillStatusGrid(environmentComponents, ("元件", "安裝版本", "目前狀態"),
            snapshot.Components.Select(component => (component.Name,
                component.Installed ? component.Version ?? "版本無法辨識" : "未安裝",
                component.Installed ? component.Activity : "—")));
        var modelRows = snapshot.Models switch
        {
            null => new[] { ("無法讀取模型資料夾", "—", "—") },
            { Length: 0 } => new[] { ("沒有已下載的模型", "—", "—") },
            var models => models.Select(model => (model.Name,
                model.Complete ? $"{model.Bytes / 1_000_000_000d:0.##} GB" : "—",
                model.Complete ? "已安裝" : "檔案不完整")).ToArray()
        };
        FillStatusGrid(environmentModels, ("模型名稱與標記", "檔案大小", "安裝狀態"), modelRows);
    }

    private static TableLayoutPanel StatusGrid(float name, float detail, float state)
    {
        var grid = new TableLayoutPanel { ColumnCount = 3, AutoSize = true, Margin = Padding.Empty };
        foreach (var width in new[] { name, detail, state })
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, width));
        return grid;
    }

    private void FillStatusGrid(TableLayoutPanel grid, (string, string, string) headers,
        IEnumerable<(string, string, string)> rows)
    {
        grid.SuspendLayout();
        try
        {
            while (grid.Controls.Count != 0) grid.Controls[0].Dispose();
            grid.RowStyles.Clear();
            grid.RowCount = 0;
            foreach (var (row, index) in rows.Prepend(headers).Select((row, index) => (row, index)))
            {
                grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                grid.RowCount++;
                var values = new[] { row.Item1, row.Item2, row.Item3 };
                for (var column = 0; column < values.Length; column++)
                {
                    var background = index == 0 ? Tint : index % 2 == 0 ? Canvas : Color.White;
                    var value = values[column];
                    if (index > 0 && column > 0 && value is "已安裝" or "執行中" or "未安裝" or "檔案不完整" or "未執行" or "尚未就緒")
                    {
                        var chip = new Panel
                        {
                            AccessibleName = value,
                            Dock = DockStyle.Fill,
                            Height = LogicalToDeviceUnits(36),
                            BackColor = background,
                            Margin = new Padding(0, 0, 1, 1)
                        };
                        chip.Paint += (_, args) =>
                        {
                            var ok = value is "已安裝" or "執行中";
                            var neutral = value == "未執行";
                            var tint = ok ? GreenTint : neutral ? DisabledSurface : AmberTint;
                            var color = ok ? Green : neutral ? Muted : Amber;
                            var height = LogicalToDeviceUnits(23);
                            var width = Math.Min(chip.Width - LogicalToDeviceUnits(10),
                                TextRenderer.MeasureText(value, Font).Width + LogicalToDeviceUnits(16));
                            var badge = new Rectangle(LogicalToDeviceUnits(7), (chip.Height - height) / 2, width, height);
                            DrawSurface(args.Graphics, badge, tint, null, LogicalToDeviceUnits(7));
                            TextRenderer.DrawText(args.Graphics, value, Font, badge, color, TextFormatFlags.NoPrefix |
                                TextFormatFlags.SingleLine | TextFormatFlags.HorizontalCenter |
                                TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                        };
                        grid.Controls.Add(chip, column, index);
                        continue;
                    }
                    var label = new Label
                    {
                        Text = value,
                        AccessibleName = value,
                        AutoEllipsis = true,
                        Dock = DockStyle.Fill,
                        Height = LogicalToDeviceUnits(36),
                        Margin = new Padding(0, 0, 1, 1),
                        Padding = new Padding(10, 0, 5, 0),
                        TextAlign = ContentAlignment.MiddleLeft,
                        BackColor = background,
                        ForeColor = column == 0 || index == 0 ? Ink : Muted
                    };
                    grid.Controls.Add(label, column, index);
                }
            }
        }
        finally { grid.ResumeLayout(); }
    }
}
