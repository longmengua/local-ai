using System.Diagnostics;

namespace LocalAI;

internal sealed partial class DesktopWindow
{
    private static readonly Color Canvas = Color.FromArgb(242, 246, 252);
    private static readonly Color Ink = Color.FromArgb(21, 32, 53);
    private static readonly Color Muted = Color.FromArgb(81, 96, 121);
    private static readonly Color Accent = Color.FromArgb(32, 79, 185);
    private static readonly Color AccentHover = Color.FromArgb(26, 65, 155);
    private static readonly Color Rail = Color.FromArgb(19, 30, 51);
    private static readonly Color Border = Color.FromArgb(216, 225, 239);
    private static readonly Color Tint = Color.FromArgb(234, 241, 254);
    private static readonly Color DisabledSurface = Color.FromArgb(231, 237, 247);
    private static readonly Color Green = Color.FromArgb(14, 100, 72);
    private static readonly Color GreenTint = Color.FromArgb(226, 246, 236);
    private static readonly Color Amber = Color.FromArgb(128, 72, 11);
    private static readonly Color AmberTint = Color.FromArgb(255, 242, 219);

    private readonly Panel setupPage = new() { Dock = DockStyle.Fill };
    private readonly FlowLayoutPanel modelsPage = ScrollPage();
    private readonly FlowLayoutPanel workspacePage = ScrollPage();
    private readonly Button modelNav = SectionButton("模型", 0);
    private readonly Button workspaceNav = SectionButton("工作環境", 1);
    private readonly Button environmentNav = SectionButton("環境狀態", 2);
    private enum SettingsSection { Models, Workspace, Environment }
    private readonly ComboBox models = new()
    {
        AccessibleName = "模型名稱，展開可查看大小和安裝狀態",
        DrawMode = DrawMode.OwnerDrawFixed,
        FlatStyle = FlatStyle.Flat,
        IntegralHeight = false,
        BackColor = Color.White,
        ForeColor = Ink
    };
    private readonly TextBox modelQuery = new()
    {
        AccessibleName = "搜尋 Ollama 模型",
        PlaceholderText = "例如 qwen、DeepSeek",
        BorderStyle = BorderStyle.None,
        BackColor = Color.White,
        ForeColor = Ink
    };
    private readonly Button searchModels = Action("搜尋模型", true);
    private readonly NumericUpDown minimumSize = new()
    {
        Maximum = 10_000,
        DecimalPlaces = 2,
        Increment = 0.5M,
        BorderStyle = BorderStyle.None,
        AccessibleName = "最低參數量（B，0 為不限）",
        BackColor = Color.White,
        ForeColor = Ink
    };
    private readonly Label modelCount = Copy("");
    private readonly Label searchState = Copy("");
    private readonly Label selectedModelHint = new ModelBadge
    {
        AutoSize = true,
        Padding = new Padding(9, 3, 9, 3),
        Margin = new Padding(0, 1, 0, 8),
        BackColor = Canvas,
        ForeColor = Muted
    };
    private readonly Label status = Copy("");
    private readonly Label workspacePath = PathLabel();
    private readonly Label modelPath = PathLabel();
    private readonly ToolTip pathTips = new();
    private readonly ProgressBar progress = new() { Width = 150, Height = 8, Visible = false };
    private readonly Button setup = Action("安裝 Open WebUI", true);
    private readonly Button download = Action("只下載模型");
    private readonly Button launch = Action("開啟對話", true);
    private readonly Button returnToChat = Action("返回對話", true);
    private readonly Button closeWebChat = Action("結束對話");
    private readonly Button cancel = Action("取消");
    private readonly Button workspaceButton = Action("選擇工作區");
    private readonly Button storeButton = Action("選擇模型資料夾");
    private readonly Button settings = Action("模型設定");
    private readonly Button environmentFromChat = Action("環境狀態");

    private void BuildSettingsPage()
    {
        var shell = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, Margin = Padding.Empty };
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 187));
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        var sidebar = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            BackColor = Rail,
            Margin = Padding.Empty,
            Padding = new Padding(14, 24, 14, 18),
            RowCount = 3,
            ColumnCount = 1
        };
        sidebar.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        sidebar.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        sidebar.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        var brand = Row(BrandIcon(29), Heading("Local AI", 16, Color.White));
        brand.Margin = new Padding(8, 0, 0, 27);
        sidebar.Controls.Add(brand, 0, 0);
        var navigation = Stack(modelNav, workspaceNav, environmentNav);
        navigation.BackColor = Rail;
        navigation.Dock = DockStyle.Top;
        sidebar.Controls.Add(navigation, 0, 1);
        var version = Copy("版本 " + Application.ProductVersion.Split('+')[0], Color.FromArgb(169, 186, 214));
        version.Margin = new Padding(8, 4, 0, 0);
        sidebar.Controls.Add(version, 0, 2);
        shell.Controls.Add(sidebar, 0, 0);

        var pageHost = new Panel { Dock = DockStyle.Fill, Margin = Padding.Empty, BackColor = Canvas };
        pageHost.Controls.Add(modelsPage);
        pageHost.Controls.Add(workspacePage);
        pageHost.Controls.Add(environmentPage);
        shell.Controls.Add(pageHost, 1, 0);
        setupPage.Controls.Add(shell);

        var library = Action("瀏覽 Ollama 模型庫 ↗");
        library.Click += (_, _) => OpenInChrome(ModelSuggestions.LibraryUrl);
        var logs = Action("查看記錄檔");
        logs.Click += (_, _) =>
        {
            if (File.Exists(logPath)) Process.Start(new ProcessStartInfo("notepad.exe") { ArgumentList = { logPath } });
        };
        var search = new TableLayoutPanel { ColumnCount = 2, AutoSize = true, Margin = new Padding(0, 0, 0, 2) };
        search.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        search.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        search.Controls.Add(ModelField(modelQuery, new Padding(0, 0, 10, 0), search: true), 0, 0);
        searchModels.Margin = Padding.Empty;
        search.Controls.Add(searchModels, 1, 0);
        var fields = new TableLayoutPanel { AutoSize = true, ColumnCount = 2, Margin = new Padding(0, 9, 0, 6) };
        fields.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        fields.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 184));
        models.ItemHeight = LogicalToDeviceUnits(33);
        models.DropDownHeight = models.ItemHeight * 8 + 2;
        var nameField = Stack(Copy("模型名稱"), ModelField(models, new Padding(0, 0, 10, 0)));
        var sizeField = Stack(Copy("最低參數量（B）"), ModelField(minimumSize, Padding.Empty));
        nameField.Anchor = sizeField.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        fields.Controls.Add(nameField, 0, 0);
        fields.Controls.Add(sizeField, 1, 0);
        models.DrawItem += DrawModelChoice;
        models.DropDown += (_, _) => models.DropDownWidth = Math.Max(models.Width, LogicalToDeviceUnits(425));
        models.DropDownClosed += (_, _) => BeginInvoke(() =>
        {
            if (closing || models.DroppedDown) return;
            models.SelectionStart = models.Text.Length;
            models.SelectionLength = 0;
        });
        searchModels.Click += async (_, _) =>
        {
            await Perform(SearchModelsAsync);
            if (!closing && modelsPage.Visible && models.Enabled && catalog.Length > 0 && models.Items.Count > 0)
            {
                models.Focus();
                models.DroppedDown = true;
            }
        };
        modelQuery.KeyDown += (_, e) =>
        {
            if (e.KeyCode != Keys.Enter) return;
            e.SuppressKeyPress = true;
            searchModels.PerformClick();
        };
        progress.Margin = new Padding(3, 13, 8, 0);
        searchState.Visible = false;
        searchState.TextChanged += (_, _) => searchState.Visible = searchState.Text.Length > 0;
        var modelContent = Stack(
            PageHeader("模型", "選擇本機模型，或從 Ollama 搜尋更多模型。", Row(returnToChat, closeWebChat, setup)),
            Card(Toolbar(Heading("模型庫", 16), modelCount), search, searchState,
                fields, Row(selectedModelHint), Row(launch, download, library)),
            Row(progress, cancel), status);
        AddPageContent(modelsPage, modelContent);

        var workspaceContent = Stack(
            PageHeader("工作環境", "管理程式開發的預設位置與本機模型儲存空間。"),
            Card(Heading("預設工作區", 15), workspacePath, Row(workspaceButton)),
            Card(Heading("模型儲存位置", 15), modelPath, Row(storeButton)),
            Row(logs));
        AddPageContent(workspacePage, workspaceContent);
        BuildEnvironmentPage();
        modelNav.Click += (_, _) => ShowSettingsSection(SettingsSection.Models);
        workspaceNav.Click += (_, _) => ShowSettingsSection(SettingsSection.Workspace);
        environmentNav.Click += (_, _) => ShowSettingsSection(SettingsSection.Environment);
        Disposed += (_, _) => pathTips.Dispose();
        ShowSettingsSection(SettingsSection.Models);
    }

    private void ShowSettingsSection(SettingsSection section)
    {
        var selected = Color.FromArgb(46, 69, 109);
        modelsPage.Visible = section == SettingsSection.Models;
        workspacePage.Visible = section == SettingsSection.Workspace;
        environmentPage.Visible = section == SettingsSection.Environment;
        modelNav.BackColor = modelsPage.Visible ? selected : Rail;
        workspaceNav.BackColor = workspacePage.Visible ? selected : Rail;
        environmentNav.BackColor = environmentPage.Visible ? selected : Rail;
        modelNav.ForeColor = modelsPage.Visible ? Color.White : Color.FromArgb(204, 215, 234);
        workspaceNav.ForeColor = workspacePage.Visible ? Color.White : Color.FromArgb(204, 215, 234);
        environmentNav.ForeColor = environmentPage.Visible ? Color.White : Color.FromArgb(204, 215, 234);
    }

    private Control BuildChatHeader()
    {
        var header = new TableLayoutPanel
        {
            Dock = DockStyle.Top,
            Height = 62,
            BackColor = Color.White,
            ColumnCount = 5,
            Padding = new Padding(18, 8, 18, 8)
        };
        header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        var label = Row(BrandIcon(25), Heading("Local AI", 15));
        label.Anchor = AnchorStyles.Left;
        header.Controls.Add(label, 0, 0);
        header.Controls.Add(settings, 1, 0);
        header.Controls.Add(environmentFromChat, 2, 0);
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.Controls.Add(toolPermission, 3, 0);
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.Controls.Add(admissionStatus, 4, 0);
        header.Paint += (_, e) =>
        {
            using var edge = new Pen(Border);
            e.Graphics.DrawLine(edge, 0, header.Height - 1, header.Width, header.Height - 1);
        };
        return header;
    }

    private void UpdateCatalogSummary()
    {
        modelCount.Text = $"本機已安裝 {installedModels.Length} 個模型";
        if (minimumSize.Value > 0)
            modelCount.Text += $"  ·  本機符合 {installedModels.Count(model => model.Matches(minimumSize.Value))} 個";
    }

    private void UpdateSelectedModelHint(string entered, string name)
    {
        if (entered.Length == 0)
        {
            selectedModelHint.BackColor = Canvas;
            selectedModelHint.ForeColor = Muted;
            selectedModelHint.Text = "可直接輸入完整的模型名稱。";
            return;
        }
        var row = installedModels.Concat(catalog).FirstOrDefault(item => item.Name.Equals(name, StringComparison.OrdinalIgnoreCase));
        var installed = IsInstalledModel(name);
        selectedModelHint.BackColor = installed ? GreenTint : Canvas;
        selectedModelHint.ForeColor = installed ? Green : Muted;
        selectedModelHint.Text = (installed ? "已安裝" : "未安裝") +
            (row?.Billions is decimal billions ? $"  ·  {billions:0.##} B" : "");
    }

    private Control ModelField(Control input, Padding margin, bool search = false)
    {
        var minimumHeight = LogicalToDeviceUnits(search ? 42 : 54);
        var field = new Panel
        {
            BackColor = Color.White,
            Height = minimumHeight,
            Margin = margin,
            Anchor = AnchorStyles.Left | AnchorStyles.Right
        };
        field.Padding = new Padding(LogicalToDeviceUnits(search ? 37 : 11), 0, LogicalToDeviceUnits(10), 0);
        field.Paint += (_, e) =>
        {
            DrawSurface(e.Graphics, field.ClientRectangle, Color.White, field.ContainsFocus ? Accent : Border,
                LogicalToDeviceUnits(9));
            if (!search) return;
            var size = LogicalToDeviceUnits(12);
            var left = LogicalToDeviceUnits(13);
            var top = (field.Height - size - LogicalToDeviceUnits(4)) / 2;
            e.Graphics.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using var stroke = new Pen(Muted, LogicalToDeviceUnits(1));
            e.Graphics.DrawEllipse(stroke, left, top, size, size);
            e.Graphics.DrawLine(stroke, left + size - 1, top + size - 1,
                left + size + LogicalToDeviceUnits(4), top + size + LogicalToDeviceUnits(4));
        };
        void PlaceInput()
        {
            // ComboBox controls choose their own collapsed height. Leave room before drawing the outline.
            field.Height = Math.Max(minimumHeight, input.Height + LogicalToDeviceUnits(10));
            input.SetBounds(field.Padding.Left, (field.Height - input.Height) / 2,
                Math.Max(0, field.ClientSize.Width - field.Padding.Horizontal), 0,
                BoundsSpecified.X | BoundsSpecified.Y | BoundsSpecified.Width);
        }
        input.Enter += (_, _) => field.Invalidate();
        input.Leave += (_, _) => field.Invalidate();
        field.Controls.Add(input);
        field.Resize += (_, _) => PlaceInput();
        input.SizeChanged += (_, _) => PlaceInput();
        input.HandleCreated += (_, _) => PlaceInput();
        PlaceInput();
        return field;
    }

    private void DrawModelChoice(object? sender, DrawItemEventArgs e)
    {
        if (e.Index < 0 || e.Index >= displayedModels.Length) return;
        var model = displayedModels[e.Index];
        var highlighted = e.State.HasFlag(DrawItemState.Selected);
        if (SystemInformation.HighContrast)
            e.DrawBackground();
        else
            e.Graphics.FillRectangle(Brushes.White, e.Bounds);
        var ink = highlighted && SystemInformation.HighContrast ? SystemColors.HighlightText : Ink;
        var flags = TextFormatFlags.SingleLine | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis |
            TextFormatFlags.NoPrefix;
        var inset = LogicalToDeviceUnits(8);
        var badgeWidth = LogicalToDeviceUnits(76);
        var sizeWidth = LogicalToDeviceUnits(64);
        var bounds = Rectangle.Inflate(e.Bounds, -inset, 0);
        if (highlighted && !SystemInformation.HighContrast)
            DrawSurface(e.Graphics, Rectangle.Inflate(e.Bounds, -2, -1), Tint, null, LogicalToDeviceUnits(6));
        if (e.State.HasFlag(DrawItemState.ComboBoxEdit) || bounds.Width <= badgeWidth + sizeWidth)
        {
            TextRenderer.DrawText(e.Graphics, model.Name, Font, bounds, ink, flags);
            return;
        }
        var label = new Rectangle(bounds.X, bounds.Y, bounds.Width - badgeWidth - sizeWidth, bounds.Height);
        var size = new Rectangle(label.Right, bounds.Y, sizeWidth, bounds.Height);
        var badge = new Rectangle(size.Right, bounds.Y, badgeWidth, bounds.Height);
        TextRenderer.DrawText(e.Graphics, model.Name, Font, label, ink, flags);
        TextRenderer.DrawText(e.Graphics, model.Billions is decimal value ? $"{value:0.##} B" : "—", Font,
            size, highlighted ? ink : Muted, flags | TextFormatFlags.Right);
        var installed = IsInstalledModel(model.Name);
        var badgeBounds = new Rectangle(badge.Right - LogicalToDeviceUnits(60),
            badge.Top + (badge.Height - LogicalToDeviceUnits(23)) / 2, LogicalToDeviceUnits(60), LogicalToDeviceUnits(23));
        if (!SystemInformation.HighContrast)
            DrawSurface(e.Graphics, badgeBounds, installed ? GreenTint : Canvas, null, LogicalToDeviceUnits(7));
        TextRenderer.DrawText(e.Graphics, installed ? "已安裝" : "未安裝", Font, badgeBounds,
            highlighted && SystemInformation.HighContrast ? ink : installed ? Green : Muted,
            flags | TextFormatFlags.HorizontalCenter);
        e.DrawFocusRectangle();
    }

    private void AddPageContent(FlowLayoutPanel page, TableLayoutPanel content)
    {
        page.Controls.Add(content);
        void ResizeContent()
        {
            var gutter = LogicalToDeviceUnits(23);
            var width = Math.Clamp(page.ClientSize.Width - 2 * gutter, LogicalToDeviceUnits(400), LogicalToDeviceUnits(832));
            content.MaximumSize = content.MinimumSize = new Size(width, 0);
            page.Padding = new Padding(Math.Max(gutter, (page.ClientSize.Width - width) / 2), LogicalToDeviceUnits(27), 0, 16);
        }
        page.ClientSizeChanged += (_, _) => ResizeContent();
        ResizeContent();
    }

    private Control PageHeader(string title, string detail, Control? actions = null)
    {
        var header = Stack(Heading(title, 24), Copy(detail));
        if (actions is not null && actions.Controls.Count > 0)
            header.Controls.Add(actions, 0, header.RowCount++);
        header.Margin = new Padding(0, 0, 0, 19);
        return header;
    }

    private PictureBox BrandIcon(int size)
    {
        var bitmap = Icon?.ToBitmap();
        var logo = new PictureBox
        {
            Image = bitmap,
            Size = new Size(size, size),
            SizeMode = PictureBoxSizeMode.Zoom,
            Margin = new Padding(0, 1, 8, 0),
            TabStop = false
        };
        logo.Disposed += (_, _) => bitmap?.Dispose();
        return logo;
    }

    private Label Heading(string text, float size, Color? color = null) =>
        new()
        {
            Text = text,
            AutoSize = true,
            ForeColor = color ?? Ink,
            Margin = new Padding(0, 0, 0, 8),
            Font = new Font(Font.FontFamily, size, FontStyle.Bold)
        };

    private static Label Copy(string text, Color? color = null) =>
        new() { Text = text, AutoSize = true, ForeColor = color ?? Muted, Margin = new Padding(0, 0, 0, 7) };

    private static Label PathLabel() => new()
    {
        AutoEllipsis = true,
        Height = 26,
        ForeColor = Muted,
        Margin = new Padding(0, 1, 0, 7)
    };

    private static FlowLayoutPanel ScrollPage() => new()
    {
        Dock = DockStyle.Fill,
        FlowDirection = FlowDirection.TopDown,
        WrapContents = false,
        AutoScroll = true,
        BackColor = Canvas,
        Margin = Padding.Empty
    };

    private static TableLayoutPanel Stack(params Control[] children) => PopulateStack(new TableLayoutPanel(), children);

    private static TableLayoutPanel PopulateStack(TableLayoutPanel table, Control[] children)
    {
        table.AutoSize = true;
        table.ColumnCount = 1;
        table.AutoSizeMode = AutoSizeMode.GrowAndShrink;
        table.Margin = Padding.Empty;
        table.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        foreach (var child in children)
        {
            child.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            table.Controls.Add(child, 0, table.RowCount++);
        }
        return table;
    }

    private static TableLayoutPanel Card(params Control[] children)
    {
        var card = PopulateStack(new SurfaceTable(), children);
        card.BackColor = Color.White;
        card.Padding = new Padding(22, 20, 22, 18);
        card.Margin = new Padding(0, 0, 0, 16);
        return card;
    }

    private static FlowLayoutPanel Row(params Control[] children)
    {
        var row = new FlowLayoutPanel { AutoSize = true, Margin = new Padding(0, 0, 0, 3) };
        row.Controls.AddRange(children);
        return row;
    }

    private static Button Action(string text, bool primary = false) => new ProductButton
    {
        Text = text,
        UseMnemonic = false,
        AutoSize = true,
        MinimumSize = new Size(90, 42),
        Margin = new Padding(0, 0, 8, 4),
        Padding = new Padding(12, 1, 12, 1),
        FlatStyle = FlatStyle.Flat,
        BackColor = primary ? Accent : Color.White,
        ForeColor = primary ? Color.White : Ink,
        FlatAppearance = { BorderColor = primary ? Accent : Border, MouseOverBackColor = primary ? AccentHover : Tint }
    };

    private static Button SectionButton(string text, int icon) => new ProductButton
    {
        Text = text,
        NavigationIcon = icon,
        TextAlign = ContentAlignment.MiddleLeft,
        BackColor = Rail,
        ForeColor = Color.White,
        Height = 44,
        FlatStyle = FlatStyle.Flat,
        Padding = new Padding(10, 1, 8, 1),
        Margin = new Padding(0, 0, 0, 5),
        FlatAppearance = { BorderSize = 0, MouseOverBackColor = Color.FromArgb(38, 57, 90) }
    };
}
