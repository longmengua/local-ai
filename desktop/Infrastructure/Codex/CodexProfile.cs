using System.Text.Json;

namespace LocalAI.Infrastructure.Codex;

internal static class CodexProfile
{
    public const string Permissions = "local-ai-workspace";
    public const string Provider = "ollama-local";

    public static void Write(string directory, string model, int port, int context)
    {
        if (port is < 1024 or > 65535 || context is < 8192 or > 262144)
            throw new ArgumentOutOfRangeException(nameof(port), "Invalid loopback port or model context.");
        Directory.CreateDirectory(directory);
        var catalog = Path.Combine(directory, "models.json");
        var metadata = new
        {
            slug = model,
            display_name = model,
            description = "Local Ollama",
            context_window = context,
            max_context_window = context,
            shell_type = "default",
            visibility = "list",
            supported_in_api = true,
            priority = 0,
            truncation_policy = new { mode = "bytes", limit = 10000 },
            input_modalities = new[] { "text" },
            base_instructions = "",
            support_verbosity = true,
            default_verbosity = "low",
            supports_parallel_tool_calls = false,
            supports_reasoning_summaries = false,
            supported_reasoning_levels = Array.Empty<string>(),
            default_reasoning_level = (string?)null,
            experimental_supported_tools = Array.Empty<string>()
        };
        File.WriteAllText(catalog, JsonSerializer.Serialize(new { models = new[] { metadata } }));
        File.WriteAllText(Path.Combine(directory, "config.toml"), $"""
            model = {JsonSerializer.Serialize(model)}
            model_provider = "{Provider}"
            model_catalog_json = {JsonSerializer.Serialize(catalog)}
            model_context_window = {context}
            web_search = "disabled"
            approval_policy = "on-request"
            default_permissions = "{Permissions}"
            project_root_markers = []

            [windows]
            sandbox = "mxc"

            [permissions.{Permissions}]
            extends = ":workspace"

            [permissions.{Permissions}.filesystem]
            ":root" = "deny"
            ":minimal" = "read"
            ":tmpdir" = "deny"
            ":slash_tmp" = "deny"
            glob_scan_max_depth = 6

            [permissions.{Permissions}.filesystem.":workspace_roots"]
            "." = "write"
            ".env" = "deny"
            "**/.env*" = "deny"
            "**/*.pem" = "deny"

            [permissions.{Permissions}.network]
            enabled = false

            [model_providers.{Provider}]
            name = "Local Ollama"
            base_url = "http://127.0.0.1:{port}/v1"
            wire_api = "responses"
            requires_openai_auth = false
            request_max_retries = 0
            stream_max_retries = 0
            stream_idle_timeout_ms = 60000
            """);
    }
}
