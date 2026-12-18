using LocalAI;
using Xunit;

public sealed class EnvironmentStatusTests
{
    [Fact]
    public void OfflineInventoryReadsTagsAndDetectsMissingBlobs()
    {
        var folder = Directory.CreateTempSubdirectory();
        try
        {
            Assert.Empty(EnvironmentStatus.ReadModels(folder.FullName, CancellationToken.None)!);
            var registry = Directory.CreateDirectory(Path.Combine(folder.FullName, "manifests", "registry.ollama.ai"));
            var official = Directory.CreateDirectory(Path.Combine(registry.FullName, "library", "example"));
            var custom = Directory.CreateDirectory(Path.Combine(registry.FullName, "community", "example"));
            var blobs = Directory.CreateDirectory(Path.Combine(folder.FullName, "blobs"));
            var digest = new string('a', 64);
            File.WriteAllBytes(Path.Combine(blobs.FullName, "sha256-" + digest), [1, 2, 3]);
            var config = $$"""{"digest":"sha256:{{digest}}","size":3}""";
            var layer = $$"""{"digest":"sha256:{{digest}}","size":3}""";
            File.WriteAllText(Path.Combine(official.FullName, "4b"), $$"""{"config":{{config}},"layers":[{{layer}}]}""");
            File.WriteAllText(Path.Combine(custom.FullName, "dev"), """{"config":{},"layers":[]}""");
            var inventory = EnvironmentStatus.ReadModels(folder.FullName, CancellationToken.None);
            Assert.NotNull(inventory);
            Assert.Equal([new("community/example:dev", 0, false), new("example:4b", 6, true)], inventory);
            File.Delete(Path.Combine(blobs.FullName, "sha256-" + digest));
            Assert.All(EnvironmentStatus.ReadModels(folder.FullName, CancellationToken.None)!,
                model => Assert.False(model.Complete));
        }
        finally { folder.Delete(recursive: true); }
    }
}
