using System.Runtime.InteropServices;
using System.Text.Json;
using LocalAI.Infrastructure.Storage;
using Xunit;

namespace LocalAI.Tests;

public sealed class LegacyImportTests
{
    [Fact]
    public async Task ImportsActiveBranchAndCodexSessionWithoutOverwritingEitherSource()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-import-");
        try
        {
            var database = Path.Combine(root.CreateSubdirectory("open-webui-data").FullName, "webui.db");
            var thread = Guid.NewGuid().ToString();
            var sessions = root.CreateSubdirectory(Path.Combine("codex-terminal-11541", "sessions", "2026", "12", "10"));
            var rollout = Path.Combine(sessions.FullName, $"rollout-2026-12-10T11-00-00-{thread}.jsonl");
            File.WriteAllLines(rollout,
            [
                JsonSerializer.Serialize(new { type = "session_meta", payload = new { id = thread, cwd = root.FullName } }),
                """{"type":"response_item","payload":{"type":"message","role":"user","content":[{"text":"Agent user"}]}}""",
                """{"type":"response_item","payload":{"type":"message","role":"assistant","content":[{"text":"Agent reply"}]}}"""
            ]);
            CreateDatabase(database);
            var state = File.ReadAllBytes(database);

            var token = TestContext.Current.CancellationToken;
            var count = await LegacyConversationImporter.ImportAsync(root.FullName, "test:model", ["test:model"], token);
            Assert.Equal(2, count);
            var store = new ConversationStore(Path.Combine(root.FullName, "native-history"));
            var history = store.ReadAll(file => throw new InvalidDataException(file)).ToArray();
            var web = Assert.Single(history, item => !item.Agent);
            Assert.Equal("Fixture chat", web.Title);
            Assert.Equal(["Prompt", "Selected branch"], web.Messages.Select(message => message.Content));
            var agent = Assert.Single(history, item => item.Agent);
            Assert.Equal(thread, agent.ThreadId);
            var copied = Assert.Single(Directory.EnumerateFiles(Path.Combine(root.FullName, "native-codex"), "*.jsonl", SearchOption.AllDirectories));
            Assert.Equal(File.ReadAllText(rollout), File.ReadAllText(copied));

            web.Messages.Add(new("user", "New native turn"));
            await store.SaveAsync(web);
            Assert.Equal(0, await LegacyConversationImporter.ImportAsync(root.FullName, "test:model", ["test:model"], token));
            Assert.Equal("New native turn", store.ReadAll(_ => { }).Single(item => !item.Agent).Messages[^1].Content);
            Assert.Equal(state, File.ReadAllBytes(database));
        }
        finally { root.Delete(recursive: true); }
    }

    private static void CreateDatabase(string path)
    {
        Assert.Equal(0, sqlite3_open_v2(path, out var database, 2 | 4, IntPtr.Zero));
        try
        {
            Assert.Equal(0, sqlite3_exec(database, """
                CREATE TABLE user (id TEXT); INSERT INTO user VALUES ('fixture');
                CREATE TABLE chat (id TEXT, user_id TEXT, title TEXT, chat TEXT, updated_at INTEGER);
                INSERT INTO chat VALUES ('fixture-chat', 'fixture', 'Fixture chat',
                    '{"models":["test:model"],"history":{"currentId":"selected","messages":{"a":{"role":"user","content":"Prompt"},"other":{"role":"assistant","parentId":"a","content":"Old branch"},"selected":{"role":"assistant","parentId":"a","content":"Selected branch"}}}}',
                    1760000000);
                """, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero));
        }
        finally { sqlite3_close(database); }
    }

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_open_v2([MarshalAs(UnmanagedType.LPUTF8Str)] string path, out IntPtr database, int flags, IntPtr vfs);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_exec(IntPtr database, [MarshalAs(UnmanagedType.LPUTF8Str)] string sql, IntPtr callback, IntPtr state, IntPtr error);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_close(IntPtr database);
}
