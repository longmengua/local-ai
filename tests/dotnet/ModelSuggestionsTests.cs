using LocalAI;
using Xunit;

public sealed class ModelSuggestionsTests
{
    [Fact]
    public void SearchResultsSortNumericallyAndKeepInstalledMetadata()
    {
        const string html = """
            <a href="/library/sample" class="group grid grid-cols-1">
                <span class="text-blue-600">27b</span><span class="text-blue-600">4b</span>
            </a>
            <a href="/community/sample" class="group grid grid-cols-1"><span>3.8M downloads</span></a>
            <a href="/docs" class="group flex gap-2">Documentation</a>
            """;
        var online = ModelSuggestions.Parse(html);
        var installed = new ModelChoice("sample:4b", 4.1M);
        Assert.Equal([installed, new("sample:27b", 27), new("community/sample:latest", null)],
            ModelSuggestions.SortChoices([installed], online, 0));
        Assert.Equal(["sample:27b"], ModelSuggestions.SortChoices([installed], online, 5).Select(model => model.Name));
        Assert.Single(ModelSuggestions.Filter(online, "community"));
    }

    [Fact]
    public void PopularSuggestionsRespectRankToolCapabilityAndSize()
    {
        const string page = """
            <a href="/library/chat-only" class="group w-full space-y-5"><span class="text-blue-600">27b</span><span>121.9M</span></a>
            <a href="/library/agent-one" class="group w-full space-y-5"><span>tools</span><span class="text-blue-600">32b</span><span class="text-blue-600">9b</span></a>
            <a href="/library/agent-two" class="group w-full space-y-5"><span>tools</span><span class="text-blue-600">0.8b</span><span class="text-blue-600">12b</span></a>
            <a href="/library/agent-large" class="group w-full space-y-5"><span>tools</span><span class="text-blue-600">20b</span></a>
            <a href="/library/agent-three" class="group w-full space-y-5"><span>tools</span><span class="text-blue-600">7b</span></a>
            <a href="/library/agent-four" class="group w-full space-y-5"><span>tools</span><span class="text-blue-600">8b</span></a>
            """;

        var catalog = ModelSuggestions.Parse(page);
        Assert.Equal(["agent-one:9b", "agent-two:12b", "agent-three:7b"],
            ModelSuggestions.Recommend(catalog, 0).Select(model => model.Name));
        Assert.Equal(["chat-only:27b", "agent-one:32b"],
            catalog.Where(model => model.Matches(27)).Select(model => model.Name));
        Assert.Equal(["agent-one:32b", "agent-large:20b"],
            ModelSuggestions.Recommend(catalog, 20).Select(model => model.Name));
        Assert.DoesNotContain(catalog, model => model.Name.Contains("121.9", StringComparison.Ordinal));
    }

    [Theory]
    [InlineData("example:latest", "27.4B", 27.4)]
    [InlineData("example:70b", "3.5B", 3.5)]
    [InlineData("example:420m-q4", null, 0.42)]
    [InlineData("example:30b-a3b-q4", null, 30d)]
    [InlineData("example-70b:latest", null, null)]
    public void UsesModelMetadataAndFallsBackToExplicitSizeTags(string name, string? metadata, double? value)
    {
        var model = new ModelChoice(name, ModelSuggestions.ReadBillions(name, metadata));
        Assert.Equal((decimal?)value, model.Billions);
        Assert.True(model.Matches(0));
        Assert.Equal(value >= 27, model.Matches(27));
    }
}
