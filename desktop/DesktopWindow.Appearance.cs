using System.Drawing.Drawing2D;

namespace LocalAI;

internal sealed partial class DesktopWindow
{
    private static GraphicsPath RoundedPath(RectangleF bounds, float radius)
    {
        var path = new GraphicsPath();
        var diameter = Math.Min(radius * 2, Math.Min(bounds.Width, bounds.Height));
        if (diameter <= 0) return path;
        path.AddArc(bounds.Left, bounds.Top, diameter, diameter, 180, 90);
        path.AddArc(bounds.Right - diameter, bounds.Top, diameter, diameter, 270, 90);
        path.AddArc(bounds.Right - diameter, bounds.Bottom - diameter, diameter, diameter, 0, 90);
        path.AddArc(bounds.Left, bounds.Bottom - diameter, diameter, diameter, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static void DrawSurface(Graphics graphics, Rectangle bounds, Color fill, Color? edge, float radius)
    {
        if (bounds.Width < 2 || bounds.Height < 2) return;
        var mode = graphics.SmoothingMode;
        graphics.SmoothingMode = SmoothingMode.AntiAlias;
        using var shape = RoundedPath(new RectangleF(bounds.X + 0.5f, bounds.Y + 0.5f,
            bounds.Width - 1f, bounds.Height - 1f), radius);
        using var brush = new SolidBrush(fill);
        graphics.FillPath(brush, shape);
        if (edge is { } color)
        {
            using var line = new Pen(color);
            graphics.DrawPath(line, shape);
        }
        graphics.SmoothingMode = mode;
    }

    private sealed class SurfaceTable : TableLayoutPanel
    {
        public Color Outline { get; set; } = Border;

        public SurfaceTable() => SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            e.Graphics.Clear(Parent?.BackColor ?? Canvas);
            DrawSurface(e.Graphics, ClientRectangle, BackColor, Outline, LogicalToDeviceUnits(14));
        }
    }

    private sealed class ModelBadge : Label
    {
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            e.Graphics.Clear(Parent?.BackColor ?? Color.White);
            DrawSurface(e.Graphics, ClientRectangle, BackColor, null, LogicalToDeviceUnits(7));
        }
    }

    private sealed class ProductButton : Button
    {
        public int NavigationIcon { get; init; } = -1;
        private bool hovered;
        private bool held;

        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hovered = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hovered = false; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); held = e.Button == MouseButtons.Left; Invalidate(); }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); held = false; Invalidate(); }
        protected override void OnMouseCaptureChanged(EventArgs e) { base.OnMouseCaptureChanged(e); held = false; Invalidate(); }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (SystemInformation.HighContrast)
            {
                base.OnPaint(e);
                return;
            }
            var nav = NavigationIcon >= 0;
            var fill = !Enabled ? DisabledSurface : hovered
                ? (held ? ControlPaint.Dark(FlatAppearance.MouseOverBackColor, 0.06f) : FlatAppearance.MouseOverBackColor)
                : BackColor;
            var foreground = Enabled ? ForeColor : Muted;
            e.Graphics.Clear(Parent?.BackColor ?? Canvas);
            Color? outline = nav ? null : Enabled ? FlatAppearance.BorderColor : Border;
            if (Focused && ShowFocusCues) outline = nav ? Color.FromArgb(155, 184, 240) : Accent;
            DrawSurface(e.Graphics, ClientRectangle, fill, outline, LogicalToDeviceUnits(9));

            var horizontalInset = LogicalToDeviceUnits(nav ? 12 : 10);
            var text = Rectangle.Inflate(ClientRectangle, -horizontalInset, 0);
            if (nav)
            {
                var size = LogicalToDeviceUnits(17);
                var icon = new Rectangle(text.Left, (Height - size) / 2, size, size);
                DrawNavigationIcon(e.Graphics, icon, foreground, NavigationIcon);
                var offset = size + LogicalToDeviceUnits(11);
                text = new Rectangle(text.Left + offset, text.Top, Math.Max(0, text.Width - offset), text.Height);
            }
            var flags = TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis |
                TextFormatFlags.NoPrefix | (nav ? TextFormatFlags.Left : TextFormatFlags.HorizontalCenter);
            TextRenderer.DrawText(e.Graphics, Text, Font, text, foreground, flags);
        }
    }

    private static void DrawNavigationIcon(Graphics graphics, Rectangle bounds, Color color, int icon)
    {
        var state = graphics.Save();
        graphics.TranslateTransform(bounds.X, bounds.Y);
        graphics.ScaleTransform(bounds.Width / 18f, bounds.Height / 18f);
        graphics.SmoothingMode = SmoothingMode.AntiAlias;
        using var pen = new Pen(color, 1.35f) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round };
        switch (icon)
        {
            case 0:
                graphics.DrawPolygon(pen, new[] { new Point(9, 2), new Point(16, 6), new Point(9, 10), new Point(2, 6) });
                graphics.DrawLines(pen, new[] { new Point(2, 10), new Point(9, 14), new Point(16, 10) });
                break;
            case 1:
                graphics.DrawPolygon(pen, new[] { new Point(2, 4), new Point(7, 4), new Point(9, 6), new Point(16, 6),
                    new Point(16, 14), new Point(2, 14) });
                break;
            case 2:
                graphics.DrawLines(pen, new[] { new Point(1, 10), new Point(5, 10), new Point(8, 4),
                    new Point(11, 14), new Point(13, 9), new Point(17, 9) });
                break;
        }
        graphics.Restore(state);
    }

    private static TableLayoutPanel Toolbar(Control left, Control right)
    {
        var bar = new TableLayoutPanel { AutoSize = true, ColumnCount = 2, Margin = Padding.Empty };
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        bar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        left.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        right.Anchor = AnchorStyles.Right;
        bar.Controls.Add(left, 0, 0);
        bar.Controls.Add(right, 1, 0);
        return bar;
    }
}
