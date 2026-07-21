using System.Text.Json;
using DocumentProcessor.Storage.Catalog;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Storage.Tests;

public sealed class CatalogSearchTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"catalog-search-{Guid.NewGuid():N}");
    public CatalogSearchTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task RebuildsDeletedSqliteFromPortableCatalogAndMarkdown()
    {
        var projects = new ProjectFileSystem();
        await projects.CreateAsync(_root, "Search Project");
        var projectRoot = Path.Combine(_root, "Search Project");
        await File.WriteAllTextAsync(Path.Combine(projectRoot, "sanitized", "documents", "DOC-7.md"), "Pump CHWP-7 starts on demand.");
        await File.WriteAllTextAsync(Path.Combine(projectRoot, "index", "catalog.jsonl"), JsonSerializer.Serialize(new
        {
            documentId = "DOC-7",
            title = "Pump sequence",
            revision = "B",
            relativePath = "ignored",
            markdownPath = "sanitized/documents/DOC-7.md",
            approvalStatus = "approved",
        }) + "\n");
        var database = new CatalogDatabase();

        var results = await database.SearchAsync(projectRoot, "CHWP-7");

        var result = Assert.Single(results);
        Assert.Equal("DOC-7", result.DocumentId);
        Assert.True(File.Exists(Path.Combine(projectRoot, "index", "catalog.sqlite")));
        File.Delete(Path.Combine(projectRoot, "index", "catalog.sqlite"));
        Assert.Single(await database.SearchAsync(projectRoot, "Pump"));
    }

    public void Dispose() { if (Directory.Exists(_root)) Directory.Delete(_root, true); }
}
