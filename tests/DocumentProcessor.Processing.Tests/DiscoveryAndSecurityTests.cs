using DocumentProcessor.Processing.Discovery;
using DocumentProcessor.Processing.Security;

namespace DocumentProcessor.Processing.Tests;

public sealed class DiscoveryAndSecurityTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-processor-{Guid.NewGuid():N}");

    public DiscoveryAndSecurityTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task Discover_SummarizesTemporaryAndUnsupportedFiles()
    {
        await File.WriteAllTextAsync(Path.Combine(_root, "spec.md"), "# Spec");
        await File.WriteAllTextAsync(Path.Combine(_root, "~$spec.docx"), "temporary");
        await File.WriteAllTextAsync(Path.Combine(_root, "model.dwg"), "unsupported");

        var result = await new FileDiscoveryService().DiscoverAsync(_root, includeSubfolders: true);

        Assert.Equal(3, result.Files.Count);
        Assert.Equal(1, result.TemporaryFileCount);
        Assert.Equal(1, result.UnsupportedFileCount);
    }

    [Fact]
    public void ArchivePath_RejectsTraversal() =>
        Assert.Throws<InvalidDataException>(() => ArchiveEntryPath.Validate(_root, "../outside.txt"));

    [Fact]
    public void ArchivePath_AllowsContainedPath()
    {
        var result = ArchiveEntryPath.Validate(_root, "documents/spec.md");
        Assert.StartsWith(Path.GetFullPath(_root), result, StringComparison.OrdinalIgnoreCase);
    }

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }
}

