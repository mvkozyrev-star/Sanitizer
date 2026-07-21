using System.IO.Compression;
using System.Text;
using DocumentProcessor.Processing.Security;

namespace DocumentProcessor.Processing.Tests;

public sealed class SecureZipExtractorTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-processor-zip-{Guid.NewGuid():N}");

    public SecureZipExtractorTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task Extract_ValidArchivePublishesCompleteTreeAtomically()
    {
        var archive = CreateZip("valid.zip", ("docs/spec.txt", "safe content"));
        var destination = Path.Combine(_root, "output");

        var result = await new SecureZipExtractor().ExtractAsync(archive, destination);

        Assert.Single(result.ExtractedFiles);
        Assert.Equal("safe content", await File.ReadAllTextAsync(Path.Combine(destination, "docs", "spec.txt")));
        Assert.DoesNotContain(Directory.EnumerateDirectories(_root), path => path.EndsWith(".partial", StringComparison.OrdinalIgnoreCase));
    }

    [Fact]
    public async Task Extract_RejectsPathTraversalAndRemovesStagingTree()
    {
        var archive = CreateZip("traversal.zip", ("../escape.txt", "escape"));
        var destination = Path.Combine(_root, "traversal-output");

        await Assert.ThrowsAsync<InvalidDataException>(() => new SecureZipExtractor().ExtractAsync(archive, destination));

        Assert.False(Directory.Exists(destination));
        Assert.False(File.Exists(Path.Combine(_root, "escape.txt")));
    }

    [Theory]
    [InlineData("file.txt:secret")]
    [InlineData("CON.txt")]
    [InlineData("folder./file.txt")]
    [InlineData("folder /file.txt")]
    public async Task Extract_RejectsUnsafeWindowsPathSegments(string entryName)
    {
        var archive = CreateZip($"unsafe-{Guid.NewGuid():N}.zip", (entryName, "content"));

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(archive, Path.Combine(_root, $"unsafe-output-{Guid.NewGuid():N}")));
    }

    [Fact]
    public async Task Extract_RejectsExcessiveEntries()
    {
        var archive = CreateZip("entries.zip", ("one.txt", "1"), ("two.txt", "2"));
        var limits = new ArchiveLimits { MaximumEntries = 1 };

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(archive, Path.Combine(_root, "entries-output"), limits));
    }

    [Fact]
    public async Task Extract_RejectsExcessiveExpandedSize()
    {
        var archive = CreateZip("size.zip", ("large.txt", new string('A', 2048)));
        var limits = new ArchiveLimits { MaximumExpandedBytes = 1024, MaximumSingleEntryBytes = 4096, MaximumCompressionRatio = 1000 };

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(archive, Path.Combine(_root, "size-output"), limits));
    }

    [Fact]
    public async Task Extract_RejectsUnsafeCompressionRatio()
    {
        var archive = CreateZip("ratio.zip", ("compressible.txt", new string('A', 100_000)));
        var limits = new ArchiveLimits { MaximumCompressionRatio = 2, MaximumExpandedBytes = 200_000, MaximumSingleEntryBytes = 200_000 };

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(archive, Path.Combine(_root, "ratio-output"), limits));
    }

    [Fact]
    public async Task Extract_RejectsCollidingEntries()
    {
        var path = Path.Combine(_root, "collision.zip");
        using (var archive = ZipFile.Open(path, ZipArchiveMode.Create))
        {
            WriteEntry(archive, "same.txt", "first");
            WriteEntry(archive, "same.txt", "second");
        }

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(path, Path.Combine(_root, "collision-output")));
    }

    [Fact]
    public async Task Extract_RejectsSymbolicLinkEntry()
    {
        var path = Path.Combine(_root, "link.zip");
        using (var archive = ZipFile.Open(path, ZipArchiveMode.Create))
        {
            var entry = archive.CreateEntry("link");
            entry.ExternalAttributes = 0xA000 << 16;
            await using var writer = new StreamWriter(entry.Open());
            await writer.WriteAsync("target");
        }

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(path, Path.Combine(_root, "link-output")));
    }

    [Fact]
    public async Task Extract_RejectsArchiveNestedBeyondLimit()
    {
        var innerBytes = CreateZipBytes(("leaf.txt", "content"));
        var middleBytes = CreateZipBytes(("inner.zip", innerBytes));
        var outer = Path.Combine(_root, "outer.zip");
        await File.WriteAllBytesAsync(outer, CreateZipBytes(("middle.zip", middleBytes)));
        var limits = new ArchiveLimits { MaximumNestingDepth = 1, MaximumCompressionRatio = 1000 };

        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new SecureZipExtractor().ExtractAsync(outer, Path.Combine(_root, "nested-output"), limits));
    }

    [Fact]
    public async Task Extract_CanceledOperationDoesNotPublishDestination()
    {
        var archive = CreateZip("cancel.zip", ("file.txt", "content"));
        using var cancellation = new CancellationTokenSource();
        cancellation.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            new SecureZipExtractor().ExtractAsync(archive, Path.Combine(_root, "cancel-output"), cancellationToken: cancellation.Token));

        Assert.False(Directory.Exists(Path.Combine(_root, "cancel-output")));
    }

    private string CreateZip(string name, params (string Name, string Content)[] entries)
    {
        var path = Path.Combine(_root, name);
        using var archive = ZipFile.Open(path, ZipArchiveMode.Create);
        foreach (var entry in entries)
        {
            WriteEntry(archive, entry.Name, entry.Content);
        }

        return path;
    }

    private static byte[] CreateZipBytes(params (string Name, object Content)[] entries)
    {
        using var stream = new MemoryStream();
        using (var archive = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true))
        {
            foreach (var (name, content) in entries)
            {
                var entry = archive.CreateEntry(name, CompressionLevel.Optimal);
                using var output = entry.Open();
                var bytes = content is byte[] binary ? binary : Encoding.UTF8.GetBytes((string)content);
                output.Write(bytes);
            }
        }

        return stream.ToArray();
    }

    private static void WriteEntry(ZipArchive archive, string name, string content)
    {
        var entry = archive.CreateEntry(name, CompressionLevel.Optimal);
        using var writer = new StreamWriter(entry.Open(), Encoding.UTF8);
        writer.Write(content);
    }

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }
}
