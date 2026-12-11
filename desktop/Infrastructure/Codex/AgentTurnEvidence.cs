namespace LocalAI.Infrastructure.Codex;

internal sealed record ToolEvidence(string Kind, string Status, int? ExitCode);

internal sealed record AgentTurnEvidence(string Status, bool ObservedDiff, IReadOnlyList<ToolEvidence> Tools)
{
    public IReadOnlyList<string> Approvals { get; init; } = [];
    public int SuccessfulCommands => Tools.Count(tool =>
        tool.Kind == "commandExecution" && tool.Status == "completed" && tool.ExitCode == 0);

    public int UnverifiedCommands => Tools.Count(tool => tool.Kind == "commandExecution") - SuccessfulCommands;

    public int CompletedEdits => Tools.Count(tool => tool.Kind == "fileChange" && tool.Status == "completed");
}
