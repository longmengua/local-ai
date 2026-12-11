namespace LocalAI;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        using var instance = new Mutex(true, @"Local\LocalAIDesktop", out bool first);
        if (!first)
        {
            MessageBox.Show("Local AI 已開啟，請從工作列返回原本的視窗。", "Local AI");
            return;
        }
        Application.Run(new DesktopWindow());
    }
}
