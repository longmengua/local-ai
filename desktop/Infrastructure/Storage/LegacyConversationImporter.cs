using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using LocalAI.Infrastructure.Codex;

namespace LocalAI.Infrastructure.Storage;

internal static class LegacyConversationImporter
{
    public static async Task<int> ImportAsync(string runtime, string model, IReadOnlyCollection<string> installed,
        CancellationToken cancellation)
    {
        var store = new ConversationStore(Path.Combine(runtime, "native-history"));
        var imported = 0;
        foreach (var row in LegacyWebUiDatabase.Read(Path.Combine(runtime, "open-webui-data", "webui.db")))
        {
            cancellation.ThrowIfCancellationRequested();
            var id = ImportId("webui", row.Id);
            if (store.Exists(id)) continue;
            using var document = JsonDocument.Parse(row.Json);
            var chat = document.RootElement;
            var selected = chat.TryGetProperty("models", out var preferred) && preferred.ValueKind == JsonValueKind.Array
                ? preferred.EnumerateArray().Select(value => value.ValueKind == JsonValueKind.String
                    ? value.GetString()?.Split('/')[^1] : null).FirstOrDefault(value => value is not null && installed.Contains(value))
                : null;
            var conversation = new Conversation(id, selected ?? model, null, false)
            {
                ImportedTitle = row.Title,
                Updated = FromEpoch(row.Updated)
            };
            foreach (var message in ActiveMessages(chat))
                AddMessage(conversation.Messages, GetString(message, "role"), GetString(message, "content"));
            if (conversation.Messages.Count == 0) continue;
            await store.ImportAsync(conversation);
            imported++;
        }

        var terminal = Path.Combine(runtime, "codex-terminal-11541", "sessions");
        if (!Directory.Exists(terminal)) return imported;
        var native = Path.Combine(runtime, "native-codex", "sessions");
        var options = new EnumerationOptions { RecurseSubdirectories = true, AttributesToSkip = FileAttributes.ReparsePoint };
        foreach (var file in Directory.EnumerateFiles(terminal, "rollout-*.jsonl", options))
        {
            cancellation.ThrowIfCancellationRequested();
            var conversation = ReadCodexSession(file, model);
            if (conversation is null || store.Exists(conversation.Id)) continue;
            var destination = Path.Combine(native, Path.GetRelativePath(terminal, file));
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            if (!File.Exists(destination)) File.Copy(file, destination);
            await store.ImportAsync(conversation);
            imported++;
        }
        return imported;
    }

    internal static IEnumerable<JsonElement> ActiveMessages(JsonElement chat)
    {
        if (chat.TryGetProperty("history", out var history) && history.ValueKind == JsonValueKind.Object &&
            history.TryGetProperty("messages", out var messages) && messages.ValueKind == JsonValueKind.Object &&
            GetString(history, "currentId") is { } current)
        {
            var branch = new Stack<JsonElement>();
            var seen = new HashSet<string>(StringComparer.Ordinal);
            for (string? id = current; id is not null && seen.Add(id) && messages.TryGetProperty(id, out var item);
                id = GetString(item, "parentId"))
                branch.Push(item);
            if (branch.Count > 0) return branch;
        }
        return chat.TryGetProperty("messages", out var linear) && linear.ValueKind == JsonValueKind.Array
            ? linear.EnumerateArray().ToArray() : [];
    }

    internal static Conversation? ReadCodexSession(string path, string model)
    {
        using var lines = File.ReadLines(path).GetEnumerator();
        if (!lines.MoveNext()) return null;
        using var metadata = JsonDocument.Parse(lines.Current);
        if (GetString(metadata.RootElement, "type") != "session_meta" ||
            !metadata.RootElement.TryGetProperty("payload", out var session) ||
            !Guid.TryParse(GetString(session, "id"), out var id)) return null;
        string? workspace = GetString(session, "cwd");
        try { workspace = workspace is null ? null : WorkspaceBoundary.RequireRoot(workspace); }
        catch (Exception error) when (error is ArgumentException or IOException or UnauthorizedAccessException) { workspace = null; }
        var conversation = new Conversation(ImportId("codex", id.ToString()), model, workspace, workspace is not null)
        {
            ThreadId = workspace is null ? null : id.ToString(),
            Updated = File.GetLastWriteTimeUtc(path)
        };
        while (lines.MoveNext())
        {
            JsonDocument item;
            try { item = JsonDocument.Parse(lines.Current); }
            catch (JsonException) { continue; }
            using (item)
            {
                var entry = item.RootElement;
                if (GetString(entry, "type") != "response_item" || !entry.TryGetProperty("payload", out var message) ||
                    GetString(message, "type") != "message" || !message.TryGetProperty("content", out var content) ||
                    content.ValueKind != JsonValueKind.Array) continue;
                var text = string.Join("\n", content.EnumerateArray().Select(part => GetString(part, "text")).Where(value => value is not null));
                AddMessage(conversation.Messages, GetString(message, "role"), text);
            }
        }
        return conversation.Messages.Count == 0 ? null : conversation;
    }

    private static void AddMessage(List<ChatMessage> messages, string? role, string? content)
    {
        if (role is "user" or "assistant" && !string.IsNullOrWhiteSpace(content)) messages.Add(new(role, content));
    }

    private static string? GetString(JsonElement value, string property) =>
        value.ValueKind == JsonValueKind.Object && value.TryGetProperty(property, out var field) && field.ValueKind == JsonValueKind.String
            ? field.GetString() : null;

    private static Guid ImportId(string source, string id) =>
        new(SHA256.HashData(Encoding.UTF8.GetBytes(source + ":" + id)).AsSpan(0, 16));

    private static DateTimeOffset FromEpoch(long epoch)
    {
        try { return DateTimeOffset.FromUnixTimeSeconds(epoch); }
        catch (ArgumentOutOfRangeException) { return DateTimeOffset.UtcNow; }
    }
}
