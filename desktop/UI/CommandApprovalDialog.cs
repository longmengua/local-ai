using System.Globalization;
using LocalAI.Infrastructure.Codex;

namespace LocalAI.UI;

internal sealed class CommandApprovalDialog : Form
{
    private readonly System.Windows.Forms.Timer timeout = new() { Interval = 120_000 };
    private string decision = "已拒絕";

    private CommandApprovalDialog(ApprovalPolicy.CommandPreview command)
    {
        Text = "Windows 主機命令核准";
        StartPosition = FormStartPosition.CenterParent;
        Size = new Size(700, 330);
        MinimumSize = new Size(520, 270);
        var description = new Label { Dock = DockStyle.Fill, Text = "核准後，下列命令可在工作區沙箱外，以目前的 Windows 帳戶執行一次。請核對完整命令和工作目錄。" };
        var preview = new TextBox
        {
            Dock = DockStyle.Fill,
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Both,
            WordWrap = false,
            AccessibleName = "待核准命令",
            Text = $"工作目錄\r\n{ShowControlCharacters(command.Directory)}\r\n\r\n命令\r\n{ShowControlCharacters(command.Command)}"
        };
        var reject = new Button { Text = "拒絕", AutoSize = true, DialogResult = DialogResult.Cancel };
        var accept = new Button { Text = "核准一次", AutoSize = true };
        accept.Click += (_, _) => { decision = "已核准一次"; DialogResult = DialogResult.OK; };
        var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft };
        actions.Controls.AddRange([reject, accept]);
        var content = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12), RowCount = 3, ColumnCount = 1 };
        content.RowStyles.Add(new RowStyle(SizeType.Absolute, 54));
        content.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        content.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
        content.Controls.Add(description);
        content.Controls.Add(preview);
        content.Controls.Add(actions);
        Controls.Add(content);
        CancelButton = reject;
        ActiveControl = reject;
        timeout.Tick += (_, _) => { decision = "核准逾時"; DialogResult = DialogResult.Cancel; };
    }

    public static (bool Approved, string Status) Request(Form owner, ApprovalPolicy.CommandPreview command, CancellationToken cancellation)
    {
        cancellation.ThrowIfCancellationRequested();
        using var dialog = new CommandApprovalDialog(command);
        _ = dialog.Handle;
        using var registration = cancellation.Register(() =>
        {
            try { dialog.BeginInvoke(() => { if (!dialog.IsDisposed) dialog.DialogResult = DialogResult.Cancel; }); }
            catch (InvalidOperationException) { }
        });
        dialog.timeout.Start();
        var accepted = dialog.ShowDialog(owner) == DialogResult.OK;
        dialog.timeout.Stop();
        cancellation.ThrowIfCancellationRequested();
        return (accepted, dialog.decision);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) timeout.Dispose();
        base.Dispose(disposing);
    }

    private static string ShowControlCharacters(string text) => string.Concat(text.Select(character =>
        char.IsControl(character) || char.GetUnicodeCategory(character) == UnicodeCategory.Format
            ? $"\\u{(int)character:X4}" : character.ToString()));
}
