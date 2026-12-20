namespace LocalAI;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        var isolated = args is ["--isolated"];
        using var instance = new Mutex(true, isolated ? @"Local\LocalAIDesktop-Verification" : @"Local\LocalAIDesktop", out bool first);
        if (!first)
        {
            MessageBox.Show("Local AI 已開啟，請從工作列返回原本的視窗。", "Local AI");
            return;
        }
        Application.Run(new DesktopWindow(isolated));
    }
}
