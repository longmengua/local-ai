using System.Net;
using System.Text.Json;
using System.Threading.Channels;
using LocalAI.Infrastructure.Codex;
using LocalAI.Infrastructure.Storage;
using Xunit;

namespace LocalAI.Tests;

public sealed class RuntimeTests
{
    private CancellationToken TestCancellation => TestContext.Current.CancellationToken;

    [Fact]
    public async Task OllamaStreamsTextAndTerminalMetrics()
    {
        using var client = new OllamaClient(11534, new OllamaResponse("""
            {"message":{"content":"Part "},"done":false}
            {"message":{"content":"two"},"done":false}
            {"message":{"content":""},"done":true,"eval_count":2,"eval_duration":100}
            """));
        var chunks = new List<ChatChunk>();
        await foreach (var chunk in client.ChatAsync("test:model", [new("user", "Hello")], TestCancellation))
            chunks.Add(chunk);
        Assert.Equal("Part two", string.Concat(chunks.Select(chunk => chunk.Text)));
        Assert.True(chunks[^1].Done);
        Assert.Equal(2, chunks[^1].Tokens);
    }

    [Fact]
    public async Task OllamaReportsMidStreamFailure()
    {
        using var client = new OllamaClient(11534, new OllamaResponse("""
            {"message":{"content":"Incomplete"},"done":false}
            """));
        await Assert.ThrowsAsync<EndOfStreamException>(async () =>
        {
            await foreach (var _ in client.ChatAsync("test:model", [], TestCancellation)) { }
        });
    }

    [Fact]
    public async Task JsonRpcCorrelatesReplyAndPublishesServerRequests()
    {
        using var input = new IncomingLines();
        using var output = new StringWriter();
        await using var rpc = new JsonRpcStdio(input, output);
        var response = rpc.RequestAsync("initialize", new { }, TestCancellation);
        using var outgoing = JsonDocument.Parse(output.ToString());
        Assert.Equal("initialize", outgoing.RootElement.GetProperty("method").GetString());
        input.Add("""{"id":"server-2","method":"item/commandExecution/requestApproval","params":{}}""");
        input.Add("""{"id":1,"result":{"ready":true}}""");
        Assert.True((await response).GetProperty("ready").GetBoolean());
        await using var events = rpc.Events(TestCancellation).GetAsyncEnumerator(TestCancellation);
        Assert.True(await events.MoveNextAsync());
        Assert.Equal("server-2", events.Current.GetProperty("id").GetString());
    }

    [Fact]
    public async Task JsonRpcPreservesFailureForLaterRequests()
    {
        using var input = new StringReader("");
        using var output = new StringWriter();
        await using var rpc = new JsonRpcStdio(input, output);
        await Assert.ThrowsAsync<EndOfStreamException>(() => rpc.RequestAsync("initialize", new { }, TestCancellation));
        Assert.Empty(output.ToString());
    }

    [Fact]
    public async Task ConversationRestoresMessagesAndSession()
    {
        var directory = Directory.CreateTempSubdirectory("local-ai-history-");
        try
        {
            var store = new ConversationStore(directory.FullName);
            var conversation = new Conversation(Guid.NewGuid(), "test:model", directory.FullName, true) { ThreadId = "synthetic-thread" };
            conversation.Messages.Add(new("user", "First"));
            await store.SaveAsync(conversation);
            conversation.Messages.Add(new("assistant", "Next"));
            conversation.LastAgentRun = new("Done", true, [new("commandExecution", "completed", 0), new("commandExecution", "inProgress", null)]);
            await store.SaveAsync(conversation);
            var restored = Assert.Single(store.ReadAll(file => throw new InvalidDataException(file)));
            Assert.Equal(conversation.ThreadId, restored.ThreadId);
            Assert.Equal(conversation.Messages, restored.Messages);
            var evidence = Assert.IsType<AgentTurnEvidence>(restored.LastAgentRun);
            Assert.True(evidence.ObservedDiff);
            Assert.Equal(1, evidence.SuccessfulCommands);
            Assert.Equal(1, evidence.UnverifiedCommands);
        }
        finally { directory.Delete(recursive: true); }
    }

    [Fact]
    public void WorkspaceAndApprovalRejectSiblingNetworkAndPersistentGrant()
    {
        var directory = Directory.CreateTempSubdirectory("local-ai-policy-");
        try
        {
            var workspace = directory.CreateSubdirectory("work").FullName;
            Assert.False(WorkspaceBoundary.Contains(workspace, Path.Combine(directory.FullName, "work-other", "file.txt")));
            Assert.True(WorkspaceBoundary.Contains(workspace, Path.Combine(workspace, "file.txt")));
            const string method = "item/commandExecution/requestApproval";
            var transient = JsonSerializer.SerializeToElement(new { cwd = workspace, command = "fixture", availableDecisions = new[] { "accept" } });
            var network = JsonSerializer.SerializeToElement(new { cwd = workspace, command = "fixture", networkApprovalContext = new { } });
            var persistent = JsonSerializer.SerializeToElement(new { cwd = workspace, command = "fixture", availableDecisions = new[] { "acceptForSession" } });
            Assert.True(ApprovalPolicy.IsScopedCommand(method, transient, workspace));
            Assert.False(ApprovalPolicy.IsScopedCommand(method, network, workspace));
            Assert.False(ApprovalPolicy.IsScopedCommand(method, persistent, workspace));
            var request = JsonSerializer.SerializeToElement(new
            {
                method,
                @params = new { threadId = "thread", turnId = "turn", cwd = workspace, command = "fixture" }
            });
            Assert.NotNull(ApprovalPolicy.PreviewForTurn(request, workspace, "thread", "turn"));
            Assert.Null(ApprovalPolicy.PreviewForTurn(request, workspace, "thread", "different-turn"));
        }
        finally { directory.Delete(recursive: true); }
    }

    private sealed class OllamaResponse(string body) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.Equal("/api/chat", request.RequestUri?.AbsolutePath);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(body) });
        }
    }

    private sealed class IncomingLines : TextReader
    {
        private readonly Channel<string> lines = Channel.CreateUnbounded<string>();

        public void Add(string value) => Assert.True(lines.Writer.TryWrite(value));

        public override async ValueTask<string?> ReadLineAsync(CancellationToken cancellationToken) =>
            await lines.Reader.ReadAsync(cancellationToken);
    }
}
