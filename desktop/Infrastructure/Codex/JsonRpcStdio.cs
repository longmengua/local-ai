using System.Collections.Concurrent;
using System.Text.Json;
using System.Threading.Channels;

namespace LocalAI.Infrastructure.Codex;

internal sealed class JsonRpcStdio : IAsyncDisposable
{
    private readonly TextWriter writer;
    private readonly SemaphoreSlim writeLock = new(1);
    private readonly ConcurrentDictionary<long, TaskCompletionSource<JsonElement>> replies = new();
    private readonly Channel<JsonElement> notifications = Channel.CreateBounded<JsonElement>(512);
    private readonly CancellationTokenSource lifetime = new();
    private readonly Task reader;
    private volatile Exception? streamFailure;
    private long sequence;

    public JsonRpcStdio(TextReader input, TextWriter output)
    {
        writer = output;
        reader = ReadAsync(input);
    }

    public IAsyncEnumerable<JsonElement> Events(CancellationToken cancellation) =>
        notifications.Reader.ReadAllAsync(cancellation);

    public async Task<JsonElement> RequestAsync(string method, object parameters, CancellationToken cancellation)
    {
        var id = Interlocked.Increment(ref sequence);
        var reply = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        if (!replies.TryAdd(id, reply))
            throw new InvalidOperationException("Duplicate JSON-RPC request ID.");
        try
        {
            if (streamFailure is { } failure) throw failure;
            await SendAsync(new { id, method, @params = parameters }, cancellation);
            return await reply.Task.WaitAsync(cancellation);
        }
        finally { replies.TryRemove(id, out _); }
    }

    public Task NotifyAsync(string method, CancellationToken cancellation) =>
        SendAsync(new { method }, cancellation);

    public Task RespondAsync(JsonElement id, object response, CancellationToken cancellation) =>
        SendAsync(new { id, result = response }, cancellation);

    public Task RejectRequestAsync(JsonElement id, CancellationToken cancellation) =>
        SendAsync(new { id, error = new { code = -32601, message = "Unsupported server request" } }, cancellation);

    private async Task SendAsync(object message, CancellationToken cancellation)
    {
        var line = JsonSerializer.Serialize(message);
        await writeLock.WaitAsync(cancellation);
        try
        {
            await writer.WriteLineAsync(line.AsMemory(), cancellation);
            await writer.FlushAsync(cancellation);
        }
        finally { writeLock.Release(); }
    }

    private async Task ReadAsync(TextReader input)
    {
        Exception closure = new EndOfStreamException("Codex App Server closed its JSON-RPC stream.");
        try
        {
            while (await input.ReadLineAsync(lifetime.Token) is { } line)
            {
                if (line.Length > 8_388_608)
                    throw new InvalidDataException("App Server sent an oversized JSON-RPC message.");
                using var document = JsonDocument.Parse(line);
                var message = document.RootElement;
                if (message.TryGetProperty("method", out _))
                {
                    if (!notifications.Writer.TryWrite(message.Clone()))
                        throw new InvalidDataException("App Server exceeded the event queue capacity.");
                    continue;
                }
                if (!message.TryGetProperty("id", out var id) || id.ValueKind != JsonValueKind.Number ||
                    !id.TryGetInt64(out var number) || !replies.TryGetValue(number, out var reply))
                    continue;
                if (message.TryGetProperty("error", out var error))
                    reply.TrySetException(new InvalidOperationException(error.GetProperty("message").GetString()));
                else if (message.TryGetProperty("result", out var result))
                    reply.TrySetResult(result.Clone());
                else
                    reply.TrySetException(new InvalidDataException("JSON-RPC reply lacks a result."));
            }
        }
        catch (Exception error) { closure = error; }
        finally
        {
            streamFailure = closure;
            notifications.Writer.TryComplete(closure);
            foreach (var reply in replies.Values)
                reply.TrySetException(closure);
        }
    }

    public async ValueTask DisposeAsync()
    {
        await lifetime.CancelAsync();
        await reader;
        writeLock.Dispose();
        lifetime.Dispose();
    }
}
