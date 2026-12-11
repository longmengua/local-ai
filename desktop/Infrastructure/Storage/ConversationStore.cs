using System.Text.Json;
using LocalAI.Infrastructure.Codex;

namespace LocalAI.Infrastructure.Storage;

internal sealed record Conversation(Guid Id, string Model, string? Workspace, bool Agent)
{
    public List<ChatMessage> Messages { get; init; } = [];
    public string? ThreadId { get; set; }
    public string? ImportedTitle { get; init; }
    public AgentTurnEvidence? LastAgentRun { get; set; }
    public DateTimeOffset Updated { get; set; } = DateTimeOffset.UtcNow;
    public string Title
    {
        get
        {
            var prompt = ImportedTitle ?? Messages.FirstOrDefault()?.Content.Split('\n')[0] ?? "新對話";
            return prompt.Length > 46 ? prompt[..46] + "…" : prompt;
        }
    }
}

internal sealed class ConversationStore(string directory)
{
    public IEnumerable<Conversation> ReadAll(Action<string> onUnreadable)
    {
        if (!Directory.Exists(directory)) return [];
        var conversations = new List<Conversation>();
        foreach (var file in Directory.EnumerateFiles(directory, "*.json"))
        {
            try
            {
                var item = JsonSerializer.Deserialize<Conversation>(File.ReadAllText(file));
                if (item is null || item.Id == Guid.Empty || Path.GetFileName(file) != item.Id + ".json")
                    throw new JsonException("Invalid conversation.");
                conversations.Add(item);
            }
            catch (Exception error) when (error is IOException or JsonException)
            {
                onUnreadable(Path.GetFileName(file));
            }
        }
        return conversations.OrderByDescending(item => item.Updated);
    }

    public async Task SaveAsync(Conversation conversation)
    {
        conversation.Updated = DateTimeOffset.UtcNow;
        await WriteAsync(conversation, replace: true);
    }

    public bool Exists(Guid id) => File.Exists(Path.Combine(directory, id + ".json"));

    public Task ImportAsync(Conversation conversation) => WriteAsync(conversation, replace: false);

    private async Task WriteAsync(Conversation conversation, bool replace)
    {
        Directory.CreateDirectory(directory);
        var destination = Path.Combine(directory, conversation.Id + ".json");
        var temporary = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllTextAsync(temporary, JsonSerializer.Serialize(conversation));
            try { File.Move(temporary, destination, overwrite: replace); }
            catch (IOException) when (!replace && File.Exists(destination)) { }
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }
}
