using System.Drawing.Drawing2D;
using LocalAI.Infrastructure.Storage;

namespace LocalAI.UI;

internal sealed partial class NativeChatWindow
{
    private static readonly Color Ink = Color.FromArgb(26, 51, 48);
    private static readonly Color Muted = Color.FromArgb(78, 107, 100);
    private static readonly Color Accent = Color.FromArgb(8, 108, 90);
    private static readonly Color Line = Color.FromArgb(211, 229, 221);
    private static readonly Color Sidebar = Color.FromArgb(237, 246, 241);
    private static readonly Color Canvas = Color.FromArgb(250, 253, 251);
    private static readonly Color Surface = Color.White;
    private readonly List<Conversation> conversations = [];
    private readonly ToolTip hints = new();
    private readonly Panel stage = new() { Dock = DockStyle.Fill };
    private readonly TableLayoutPanel shell = new() { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, Margin = Padding.Empty };
    private readonly RoundedSurface composer = new();
    private readonly Label welcome = new() { Text = "今天想處理什麼？", TextAlign = ContentAlignment.MiddleCenter };
    private readonly Label placeholder = new() { Text = "輸入訊息…", AutoSize = true };
    private readonly Label conversationTitle = new() { Text = "新對話", AutoEllipsis = true, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    private readonly TextBox search = new() { Dock = DockStyle.Fill, PlaceholderText = "搜尋對話", AccessibleName = "搜尋對話" };
    private readonly Button newChat = new() { Text = "＋  新增對話", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    private readonly Button compatibility = new() { Text = "舊版入口", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    private readonly Button download = new() { Text = "下載模型", AutoSize = true };
    private readonly Button toolButton = new() { Text = "工具與差異", AutoSize = true };
    private readonly Button copyReply = new() { Text = "複製回覆", AutoSize = true };
    private readonly Button sidebarButton = new() { Text = "☰", AccessibleName = "切換對話側欄", AutoSize = true };
    private readonly Font speakerFont = new("Microsoft JhengHei UI", 10F, FontStyle.Bold);
    private readonly Font titleFont = new("Microsoft JhengHei UI", 12F, FontStyle.Bold);
    private readonly Font welcomeFont = new("Microsoft JhengHei UI", 25F, FontStyle.Bold);
    private readonly Font compactFont = new("Microsoft JhengHei UI", 9F);
    private Panel? activityDrawer;
    private bool sidebarOpen = true;
    private bool activityOpen;

    private void BuildLayout()
    {
        BackColor = Canvas;
        ForeColor = Ink;
        KeyPreview = true;
        shell.BackColor = Canvas;
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, Logical(240)));
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 0));
        shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

        shell.Controls.Add(BuildSidebar(), 0, 0);
        var main = Grid(Canvas, (SizeType.Absolute, 65), (SizeType.Percent, 100));
        main.Controls.Add(BuildHeader(), 0, 0);
        main.Controls.Add(stage, 0, 1);
        shell.Controls.Add(main, 1, 0);
        activityDrawer = BuildActivity();
        activityDrawer.Visible = false;
        shell.Controls.Add(activityDrawer, 2, 0);
        Controls.Add(shell);

        stage.BackColor = Canvas;
        transcript.BackColor = Canvas;
        transcript.ForeColor = Ink;
        transcript.Margin = Padding.Empty;
        welcome.Font = welcomeFont;
        welcome.ForeColor = Ink;
        BuildComposer();
        status.ForeColor = Muted;
        status.Font = compactFont;
        StyleButton(copyReply, Canvas, Accent);
        copyReply.Font = compactFont;
        copyReply.Click += (_, _) =>
        {
            var reply = current?.Messages.LastOrDefault(message => message.Role == "assistant")?.Content;
            if (string.IsNullOrWhiteSpace(reply)) return;
            try
            {
                Clipboard.SetText(reply);
                status.Text = "已複製回覆";
            }
            catch (System.Runtime.InteropServices.ExternalException) { status.Text = "剪貼簿目前忙碌，請再試一次。"; }
        };
        stage.Controls.AddRange([transcript, welcome, composer, status, copyReply]);
        stage.Resize += (_, _) => ArrangeConversation();
        Resize += (_, _) => UpdateColumns();
        Shown += (_, _) =>
        {
            UpdateColumns();
            ArrangeConversation();
            BeginInvoke(() => { model.SelectionLength = 0; prompt.Select(); });
        };
        search.TextChanged += (_, _) => RefreshHistory();
        newChat.Click += (_, _) =>
        {
            search.Clear();
            NewConversation();
        };
        compatibility.Click += (_, _) =>
        {
            CompatibilityRequested = true;
            Close();
        };
        sidebarButton.Click += (_, _) => { sidebarOpen = !sidebarOpen; UpdateColumns(); };
        toolButton.Click += (_, _) => ShowActivity(!activityOpen);
        download.Click += async (_, _) => await Perform(DownloadAsync);
        prompt.TextChanged += (_, _) => UpdateComposer();
        prompt.KeyDown += async (_, args) =>
        {
            if (args.KeyCode != Keys.Enter || args.Shift || args.Alt || operation is not null) return;
            args.SuppressKeyPress = true;
            if (send.Enabled) await Perform(SendAsync);
        };
        KeyDown += (_, args) =>
        {
            if (!args.Control || operation is not null) return;
            if (args.KeyCode == Keys.N) newChat.PerformClick();
            else if (args.KeyCode == Keys.K)
            {
                sidebarOpen = true;
                UpdateColumns();
                search.Focus();
            }
            else return;
            args.SuppressKeyPress = true;
        };

        hints.SetToolTip(newChat, "新增對話 (Ctrl+N)");
        hints.SetToolTip(search, "搜尋對話標題 (Ctrl+K)");
        hints.SetToolTip(send, "Enter 送出，Shift+Enter 換行");
        hints.SetToolTip(sidebarButton, "顯示或隱藏歷史對話");
        hints.SetToolTip(toolButton, "查看本輪命令、檔案操作與 Git 差異");
        UpdateComposer();
    }

    private Control BuildSidebar()
    {
        var layout = Grid(Sidebar, (SizeType.Absolute, 62), (SizeType.Absolute, 49), (SizeType.Absolute, 48),
            (SizeType.Absolute, 30), (SizeType.Percent, 100), (SizeType.Absolute, 45));
        layout.Padding = new Padding(Logical(14), Logical(9), Logical(14), Logical(10));
        var brand = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = Padding.Empty };
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, Logical(38)));
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        brand.Controls.Add(new Label
        {
            Text = "L",
            Font = titleFont,
            ForeColor = Color.White,
            BackColor = Accent,
            TextAlign = ContentAlignment.MiddleCenter,
            Dock = DockStyle.Fill,
            Margin = new Padding(3, 12, 5, 17)
        });
        brand.Controls.Add(new Label
        {
            Text = "Local AI",
            Font = titleFont,
            ForeColor = Ink,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleLeft,
            Margin = new Padding(8, 0, 0, 5)
        });
        StyleButton(newChat, Accent, Color.White);
        newChat.Margin = new Padding(0, 0, 0, Logical(8));
        search.Margin = new Padding(0, Logical(10), 0, 0);
        search.BackColor = Surface;
        search.ForeColor = Ink;
        search.BorderStyle = BorderStyle.FixedSingle;
        history.BorderStyle = BorderStyle.None;
        history.BackColor = Sidebar;
        history.ForeColor = Ink;
        history.DrawMode = DrawMode.OwnerDrawFixed;
        history.ItemHeight = Logical(37);
        history.IntegralHeight = false;
        history.Margin = Padding.Empty;
        history.DrawItem += DrawHistory;
        StyleButton(compatibility, Sidebar, Muted);
        compatibility.Margin = new Padding(0, 7, 0, 0);
        layout.Controls.Add(brand);
        layout.Controls.Add(newChat);
        layout.Controls.Add(search);
        layout.Controls.Add(new Label { Text = "對話紀錄", ForeColor = Muted, Font = compactFont, Dock = DockStyle.Fill });
        layout.Controls.Add(history);
        layout.Controls.Add(compatibility);
        return layout;
    }

    private Control BuildHeader()
    {
        var header = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 3,
            RowCount = 1,
            Margin = Padding.Empty,
            Padding = new Padding(Logical(12), Logical(12), Logical(12), Logical(9)),
            BackColor = Surface
        };
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        conversationTitle.Font = titleFont;
        StyleButton(sidebarButton, Surface, Accent);
        sidebarButton.Margin = new Padding(0, 3, 6, 0);
        var actions = Flow();
        actions.AutoSize = true;
        model.BackColor = Surface;
        model.ForeColor = Ink;
        model.Margin = new Padding(0, Logical(8), Logical(6), 0);
        StyleButton(download, Surface, Accent);
        StyleButton(toolButton, Sidebar, Accent);
        actions.Controls.AddRange([model, download, toolButton]);
        header.Controls.Add(sidebarButton, 0, 0);
        header.Controls.Add(conversationTitle, 1, 0);
        header.Controls.Add(actions, 2, 0);
        return header;
    }

    private void BuildComposer()
    {
        composer.BackColor = Surface;
        composer.Padding = new Padding(Logical(15), Logical(13), Logical(11), Logical(10));
        var layout = Grid(Surface, (SizeType.Percent, 100), (SizeType.Absolute, 40));
        var editor = new Panel { Dock = DockStyle.Fill, Margin = Padding.Empty, BackColor = Surface };
        prompt.BackColor = Surface;
        prompt.ForeColor = Ink;
        placeholder.ForeColor = Muted;
        placeholder.Location = new Point(0, 2);
        placeholder.Cursor = Cursors.IBeam;
        placeholder.Click += (_, _) => prompt.Focus();
        editor.Controls.Add(prompt);
        editor.Controls.Add(placeholder);
        placeholder.BringToFront();

        var actions = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = Padding.Empty };
        actions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        actions.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        var options = Flow();
        agent.Appearance = Appearance.Button;
        agent.FlatStyle = FlatStyle.Flat;
        agent.FlatAppearance.BorderSize = 0;
        agent.Padding = new Padding(5, 3, 5, 3);
        agent.Cursor = Cursors.Hand;
        StyleButton(workspaceButton, Surface, Muted);
        workspaceButton.MaximumSize = new Size(Logical(200), 0);
        workspaceButton.AutoEllipsis = true;
        options.Controls.AddRange([agent, workspaceButton]);
        var submit = Flow();
        submit.AutoSize = true;
        StyleButton(send, Accent, Color.White);
        StyleButton(stop, Sidebar, Accent);
        submit.Controls.AddRange([send, stop]);
        actions.Controls.Add(options, 0, 0);
        actions.Controls.Add(submit, 1, 0);
        layout.Controls.Add(editor);
        layout.Controls.Add(actions);
        composer.Controls.Add(layout);
    }

    private Panel BuildActivity()
    {
        var drawer = new Panel { Dock = DockStyle.Fill, BackColor = Sidebar, Padding = new Padding(1, 0, 0, 0), Margin = Padding.Empty };
        var layout = Grid(Surface, (SizeType.Absolute, 58), (SizeType.Absolute, 42),
            (SizeType.Percent, 100), (SizeType.Absolute, 36));
        layout.Padding = new Padding(Logical(13), Logical(6), Logical(13), Logical(6));
        var heading = new Label { Text = "工具與差異", Font = titleFont, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
        var close = new Button { Text = "關閉", AccessibleName = "關閉工具面板", AutoSize = true };
        StyleButton(close, Surface, Accent);
        close.Click += (_, _) => ShowActivity(false);
        var header = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2 };
        header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.Controls.Add(heading);
        header.Controls.Add(close);
        activity.BackColor = Surface;
        activity.ForeColor = Ink;
        activity.Font = compactFont;
        resources.Font = compactFont;
        resources.ForeColor = Muted;
        resources.TextAlign = ContentAlignment.MiddleLeft;
        resources.AutoEllipsis = true;
        layout.Controls.Add(header);
        layout.Controls.Add(new Label
        {
            Text = "開發代理的命令、檔案操作與 Git 差異會顯示在這裡。",
            Font = compactFont,
            ForeColor = Muted,
            Dock = DockStyle.Fill
        });
        layout.Controls.Add(activity);
        layout.Controls.Add(resources);
        drawer.Controls.Add(layout);
        return drawer;
    }

    private void UpdateColumns()
    {
        var showSidebar = sidebarOpen && (!activityOpen || ClientSize.Width >= Logical(920));
        shell.ColumnStyles[0].Width = showSidebar ? Logical(ClientSize.Width > Logical(1030) ? 240 : 196) : 0;
        shell.ColumnStyles[2].Width = activityOpen ? Logical(ClientSize.Width > Logical(1100) ? 306 : 230) : 0;
        var mainWidth = ClientSize.Width - shell.ColumnStyles[0].Width - shell.ColumnStyles[2].Width;
        model.Width = Logical(mainWidth >= Logical(550) ? 206 : 132);
    }

    private void ArrangeConversation()
    {
        var height = stage.ClientSize.Height;
        var canvasWidth = stage.ClientSize.Width;
        if (canvasWidth < 1 || height < 1) return;
        var width = Math.Min(Logical(770), Math.Max(1, canvasWidth - Logical(44)));
        var x = (canvasWidth - width) / 2;
        var empty = current is null || current.Messages.Count == 0;
        var composerHeight = Logical(119);
        var composerY = empty
            ? Math.Max(Logical(84), Math.Min(height - composerHeight - Logical(36), height / 2 - Logical(10)))
            : Math.Max(Logical(12), height - composerHeight - Logical(42));
        composer.SetBounds(x, composerY, width, composerHeight);
        welcome.SetBounds(x, composerY - Logical(78), width, Logical(60));
        transcript.SetBounds(x, Logical(22), width, Math.Max(1, composerY - Logical(36)));
        var copyWidth = Logical(82);
        var footerY = composerY + composerHeight + Logical(6);
        status.SetBounds(x, footerY, Math.Max(1, width - copyWidth), Logical(25));
        copyReply.SetBounds(x + width - copyWidth, footerY, copyWidth, Logical(25));
        copyReply.Visible = current?.Messages.Any(message => message.Role == "assistant") == true;
        welcome.Visible = empty;
        transcript.Visible = !empty;
        conversationTitle.Text = current?.Title ?? "新對話";
    }

    private void RefreshHistory()
    {
        var filter = search.Text.Trim();
        restoring = true;
        history.BeginUpdate();
        try
        {
            history.Items.Clear();
            foreach (var item in conversations.Where(item => item.Title.Contains(filter, StringComparison.OrdinalIgnoreCase)))
                history.Items.Add(item);
            history.SelectedItem = current;
        }
        finally
        {
            history.EndUpdate();
            restoring = false;
        }
    }

    private void DrawHistory(object? sender, DrawItemEventArgs args)
    {
        if (args.Index < 0 || history.Items[args.Index] is not Conversation item) return;
        var selected = (args.State & DrawItemState.Selected) != 0;
        using var background = new SolidBrush(selected ? Color.FromArgb(213, 237, 226) : Sidebar);
        args.Graphics.FillRectangle(background, args.Bounds);
        var bounds = Rectangle.Inflate(args.Bounds, -Logical(10), 0);
        TextRenderer.DrawText(args.Graphics, item.Title, Font, bounds, Ink,
            TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        args.DrawFocusRectangle();
    }

    private void ShowActivity(bool open)
    {
        activityOpen = open;
        if (activityDrawer is not null) activityDrawer.Visible = open;
        UpdateColumns();
    }

    private void ClearActivity()
    {
        activity.Clear();
        toolButton.Text = "工具與差異";
    }

    private void UpdateMode()
    {
        agent.Text = agent.Checked ? "開發代理" : "一般聊天";
        agent.BackColor = agent.Checked ? Sidebar : Surface;
        agent.FlatAppearance.CheckedBackColor = Sidebar;
        agent.ForeColor = agent.Checked ? Accent : Muted;
        workspaceButton.Visible = agent.Checked;
    }

    private void SetBusy(bool busy)
    {
        newChat.Enabled = search.Enabled = history.Enabled = model.Enabled = download.Enabled =
            compatibility.Enabled = agent.Enabled = workspaceButton.Enabled = !busy;
        UpdateComposer();
    }

    private void UpdateComposer()
    {
        placeholder.Visible = prompt.TextLength == 0;
        send.Visible = operation is null;
        send.Enabled = !string.IsNullOrWhiteSpace(prompt.Text) && operation is null;
        stop.Visible = operation is not null;
        stop.Enabled = operation is not null;
    }

    private void AppendSpeaker(bool user)
    {
        transcript.SelectionIndent = user ? Logical(34) : 0;
        transcript.SelectionFont = speakerFont;
        transcript.SelectionColor = user ? Muted : Accent;
        transcript.AppendText(user ? "你\n" : "Local AI\n");
        transcript.SelectionIndent = user ? Logical(34) : 0;
        transcript.SelectionFont = Font;
        transcript.SelectionColor = Ink;
    }

    private int Logical(int pixels) => pixels * DeviceDpi / 96;

    private TableLayoutPanel Grid(Color background, params (SizeType Type, int Size)[] rows)
    {
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = rows.Length, BackColor = background, Margin = Padding.Empty };
        foreach (var (type, size) in rows)
            layout.RowStyles.Add(new RowStyle(type, type == SizeType.Absolute ? Logical(size) : size));
        return layout;
    }

    private static FlowLayoutPanel Flow() => new()
    {
        Dock = DockStyle.Fill,
        Margin = Padding.Empty,
        WrapContents = false,
        FlowDirection = FlowDirection.LeftToRight
    };

    private static void StyleButton(Button control, Color background, Color foreground)
    {
        control.FlatStyle = FlatStyle.Flat;
        control.FlatAppearance.BorderSize = 0;
        control.FlatAppearance.MouseOverBackColor = ControlPaint.Light(background, .13f);
        control.BackColor = background;
        control.ForeColor = foreground;
        control.Padding = new Padding(6, 3, 6, 3);
        control.Cursor = Cursors.Hand;
    }

    private void ReleaseLayout()
    {
        hints.Dispose();
        speakerFont.Dispose();
        titleFont.Dispose();
        welcomeFont.Dispose();
        compactFont.Dispose();
    }

    private sealed class RoundedSurface : Panel
    {
        public RoundedSurface() => DoubleBuffered = true;

        protected override void OnPaintBackground(PaintEventArgs args)
        {
            args.Graphics.Clear(Parent?.BackColor ?? Canvas);
            var diameter = Math.Min(28 * DeviceDpi / 96, Math.Min(Width - 2, Height - 2));
            if (diameter < 2) return;
            var corner = new Rectangle(1, 1, diameter, diameter);
            using var shape = new GraphicsPath();
            shape.AddArc(corner, 180, 90);
            corner.X = Width - diameter - 2;
            shape.AddArc(corner, 270, 90);
            corner.Y = Height - diameter - 2;
            shape.AddArc(corner, 0, 90);
            corner.X = 1;
            shape.AddArc(corner, 90, 90);
            shape.CloseFigure();
            args.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using var border = new Pen(Line);
            args.Graphics.FillPath(Brushes.White, shape);
            args.Graphics.DrawPath(border, shape);
        }
    }
}
