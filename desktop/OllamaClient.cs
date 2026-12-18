using System.Net.Http.Json;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace LocalAI;

internal sealed record ChatMessage(string Role, string Content);
internal sealed record ChatChunk(string Text, bool Done, int? Tokens, long? EvaluationNanoseconds);

internal sealed partial class OllamaClient(int port, HttpMessageHandler? handler = null) : IDisposable
{
    private readonly HttpClient client = new(handler ?? new HttpClientHandler { UseProxy = false })
    {
        BaseAddress = new Uri($"http://127.0.0.1:{port}/"),
        Timeout = Timeout.InfiniteTimeSpan
    };

    [GeneratedRegex(@"^[a-zA-Z0-9][a-zA-Z0-9._-]*(/[a-zA-Z0-9][a-zA-Z0-9._-]*)*(:[a-zA-Z0-9][a-zA-Z0-9._-]*)?$")]
    private static partial Regex ModelName();

    public static string Normalize(string value)
    {
        var name = value.Trim();
        if (name.Length > 180 || !ModelName().IsMatch(name))
            throw new InvalidOperationException("請輸入 Ollama 模型名稱，例如 qwen3.5:9b。");
        return name.Contains(':') ? name : name + ":latest";
    }

    public async Task<string[]> InstalledAsync(CancellationToken cancellation) =>
        (await ReadInstalledModelsAsync(cancellation)).Select(model => model.Name).ToArray();

    public async Task<ModelChoice[]> ReadInstalledModelsAsync(CancellationToken cancellation)
    {
        using var response = await client.GetAsync("api/tags", cancellation);
        response.EnsureSuccessStatusCode();
        using var json = await JsonDocument.ParseAsync(await response.Content.ReadAsStreamAsync(cancellation), cancellationToken: cancellation);
        return json.RootElement.GetProperty("models").EnumerateArray().Select(item =>
        {
            var name = item.GetProperty("name").GetString()!;
            var size = item.TryGetProperty("details", out var details) && details.ValueKind == JsonValueKind.Object &&
                details.TryGetProperty("parameter_size", out var parameterSize) && parameterSize.ValueKind == JsonValueKind.String
                ? parameterSize.GetString() : null;
            return new ModelChoice(name, ModelSuggestions.ReadBillions(name, size));
        }).ToArray();
    }

    public async Task<(bool Tools, int Context)> InspectAsync(string model, CancellationToken cancellation)
    {
        using var response = await client.PostAsJsonAsync("api/show", new { model }, cancellation);
        response.EnsureSuccessStatusCode();
        using var json = await JsonDocument.ParseAsync(await response.Content.ReadAsStreamAsync(cancellation), cancellationToken: cancellation);
        var root = json.RootElement;
        var tools = root.TryGetProperty("capabilities", out var capabilities) &&
            capabilities.EnumerateArray().Any(item => item.GetString() == "tools");
        var context = 16384;
        if (root.TryGetProperty("model_info", out var info))
            foreach (var item in info.EnumerateObject())
                if (item.Name.EndsWith(".context_length") && item.Value.TryGetInt32(out int maximum))
                    context = Math.Min(context, maximum);
        if (root.TryGetProperty("parameters", out var parameters) && parameters.ValueKind == JsonValueKind.String)
        {
            var assigned = Regex.Match(parameters.GetString()!, @"(?m)^num_ctx\s+(\d+)\s*$");
            if (assigned.Success && int.TryParse(assigned.Groups[1].Value, out int explicitContext))
                context = Math.Min(262144, explicitContext);
        }
        return (tools && context >= 8192, context);
    }

    public async Task PullAsync(string model, Action<string, int?> progress, CancellationToken cancellation)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post, "api/pull") { Content = JsonContent.Create(new { model, stream = true }) };
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellation);
        if (!response.IsSuccessStatusCode)
            throw new InvalidOperationException($"Ollama 拒絕下載（HTTP {(int)response.StatusCode}）。請檢查模型名稱與網路。");
        using var lines = new StreamReader(await response.Content.ReadAsStreamAsync(cancellation));
        while (await lines.ReadLineAsync(cancellation) is { } line)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var json = JsonDocument.Parse(line);
            var item = json.RootElement;
            if (item.TryGetProperty("error", out var error))
                throw new InvalidOperationException(error.GetString());
            var status = item.GetProperty("status").GetString()!;
            if (status == "success")
                return;
            int? percent = null;
            if (item.TryGetProperty("total", out var total) && total.TryGetInt64(out long bytes) && bytes > 0 &&
                item.TryGetProperty("completed", out var completed) && completed.TryGetInt64(out long received))
                percent = (int)Math.Clamp(received * 100.0 / bytes, 0, 100);
            progress(status, percent);
        }
        throw new InvalidOperationException("Ollama 的下載連線提早結束。可以再次下載以續傳。");
    }

    public async IAsyncEnumerable<ChatChunk> ChatAsync(string model, IReadOnlyList<ChatMessage> history,
        [EnumeratorCancellation] CancellationToken cancellation, int? benchmarkTokenLimit = null)
    {
        object? options = benchmarkTokenLimit is int limit
            ? new { num_ctx = 16384, temperature = 0, num_predict = limit }
            : null;
        using var request = new HttpRequestMessage(HttpMethod.Post, "api/chat")
        {
            Content = JsonContent.Create(new { model, messages = history, stream = true, think = false, options })
        };
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellation);
        response.EnsureSuccessStatusCode();
        using var lines = new StreamReader(await response.Content.ReadAsStreamAsync(cancellation));
        while (await lines.ReadLineAsync(cancellation) is { } line)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var document = JsonDocument.Parse(line);
            var item = document.RootElement;
            if (item.TryGetProperty("error", out var error))
                throw new InvalidOperationException(error.GetString());
            var value = item.TryGetProperty("message", out var message) ? message.GetProperty("content").GetString() : null;
            var done = item.GetProperty("done").GetBoolean();
            int? tokens = item.TryGetProperty("eval_count", out var count) ? count.GetInt32() : null;
            long? elapsed = item.TryGetProperty("eval_duration", out var duration) ? duration.GetInt64() : null;
            yield return new ChatChunk(value ?? "", done, tokens, elapsed);
            if (done) yield break;
        }
        throw new EndOfStreamException("Ollama 的串流提前結束。");
    }

    public async Task<long> LoadedModelVramAsync(CancellationToken cancellation)
    {
        using var response = await client.GetAsync("api/ps", cancellation);
        response.EnsureSuccessStatusCode();
        using var document = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(cancellation));
        return document.RootElement.GetProperty("models").EnumerateArray()
            .Sum(model => model.TryGetProperty("size_vram", out var bytes) ? bytes.GetInt64() : 0);
    }

    public void Dispose() => client.Dispose();
}
