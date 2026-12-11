namespace LocalAI;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        // Match older desktop builds that can still be running against the same data.
        using var instance = new Mutex(true, @"Local\LocalCodingAssistantDesktop", out bool first);
        if (!first)
        {
            MessageBox.Show("Local AI 已開啟，請從工作列返回原本的視窗。", "Local AI");
            return;
        }
        Application.Run(new DesktopWindow());
    }
}
