using System.Text.Json;

namespace LocalAI.Infrastructure.Codex;

internal static class WorkspaceBoundary
{
    public static string RequireRoot(string root)
    {
        var path = Canonical(root);
        if (Path.GetPathRoot(path) == path || !Directory.Exists(path) || HasReparsePoint(path))
            throw new ArgumentException("Select an existing workspace directory without junctions or symbolic links.");
        return path;
    }

    public static bool SamePath(string root, string? path) =>
        path is not null && Path.IsPathFullyQualified(path) &&
        Canonical(root).Equals(Canonical(path), StringComparison.OrdinalIgnoreCase);

    public static bool Contains(string root, string? path)
    {
        if (path is null || !Path.IsPathFullyQualified(path)) return false;
        var canonical = Canonical(path);
        return (SamePath(root, canonical) || canonical.StartsWith(Canonical(root) + Path.DirectorySeparatorChar,
            StringComparison.OrdinalIgnoreCase)) && !HasReparsePoint(canonical);
    }

    private static string Canonical(string path) => Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));

    private static bool HasReparsePoint(string path)
    {
        for (string? part = path; part is not null; part = Path.GetDirectoryName(part))
        {
            try
            {
                if ((File.GetAttributes(part) & FileAttributes.ReparsePoint) != 0) return true;
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return false;
    }
}

internal static class ApprovalPolicy
{
    public sealed record CommandPreview(string Command, string Directory);

    public static CommandPreview? PreviewForTurn(JsonElement request, string workspace, string threadId, string turnId)
    {
        if (!request.TryGetProperty("method", out var method) || !request.TryGetProperty("params", out var parameters) ||
            !IsScopedCommand(method.GetString(), parameters, workspace) ||
            !parameters.TryGetProperty("threadId", out var thread) || thread.GetString() != threadId ||
            !parameters.TryGetProperty("turnId", out var turn) || turn.GetString() != turnId)
            return null;
        return new CommandPreview(parameters.GetProperty("command").GetString()!, parameters.GetProperty("cwd").GetString()!);
    }

    public static bool IsScopedCommand(string? method, JsonElement parameters, string workspace)
    {
        foreach (var key in new[] { "networkApprovalContext", "additionalPermissions", "grantRoot",
                     "proposedNetworkPolicyAmendments" })
        {
            if (parameters.TryGetProperty(key, out var value) && value.ValueKind is not JsonValueKind.Null &&
                !(value.ValueKind == JsonValueKind.Array && value.GetArrayLength() == 0))
                return false;
        }

        if (method != "item/commandExecution/requestApproval") return false;
        if (parameters.TryGetProperty("availableDecisions", out var decisions) && decisions.ValueKind != JsonValueKind.Null &&
            (decisions.ValueKind != JsonValueKind.Array ||
            !decisions.EnumerateArray().Any(value => value.ValueKind == JsonValueKind.String && value.GetString() == "accept")))
            return false;
        return parameters.TryGetProperty("cwd", out var cwd) && cwd.ValueKind == JsonValueKind.String &&
            WorkspaceBoundary.Contains(workspace, cwd.GetString()) &&
            parameters.TryGetProperty("command", out var command) && command.ValueKind == JsonValueKind.String &&
            !string.IsNullOrWhiteSpace(command.GetString());
    }
}
