using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Storage.Catalog;
using DocumentProcessor.Storage.Jobs;
using DocumentProcessor.Storage.Projects;
using Microsoft.Data.Sqlite;

namespace DocumentProcessor.Storage.Tests;

public sealed class ProjectStorageTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-processor-{Guid.NewGuid():N}");

    public ProjectStorageTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task Create_WritesPortableFolderContractAndCanReopen()
    {
        var storage = new ProjectFileSystem();
        var created = await storage.CreateAsync(_root, "Central Utility");
        var projectRoot = Path.Combine(_root, "Central Utility");

        Assert.True(File.Exists(Path.Combine(projectRoot, "project.json")));
        Assert.All(ProjectLayout.RequiredDirectories, path => Assert.True(Directory.Exists(Path.Combine(projectRoot, path))));
        var reopened = await storage.OpenAsync(projectRoot);
        Assert.Equal(created.ProjectId, reopened.ProjectId);
    }

    [Fact]
    public async Task JobStore_ReturnsInterruptedWorkAfterRestart()
    {
        var storage = new ProjectFileSystem();
        var project = await storage.CreateAsync(_root, "Resume Test");
        var projectRoot = Path.Combine(_root, "Resume Test");
        var job = JobRecord.Create(project.ProjectId, "Submission", _root);
        var jobs = new JsonJobStore();
        await jobs.SaveAsync(projectRoot, job);

        var resumable = await new JsonJobStore().LoadResumableAsync(projectRoot);

        Assert.Single(resumable);
        Assert.Equal(job.JobId, resumable[0].JobId);
    }

    [Fact]
    public async Task Catalog_CanBeDeletedAndRebuiltWithFts5()
    {
        var path = Path.Combine(_root, "catalog.sqlite");
        var catalog = new CatalogDatabase();
        await catalog.RebuildAsync(path);
        File.Delete(path);
        await catalog.RebuildAsync(path);

        await using var connection = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = path,
            Pooling = false,
        }.ToString());
        await connection.OpenAsync();
        var command = connection.CreateCommand();
        command.CommandText = "SELECT name FROM sqlite_master WHERE name = 'document_search'";
        Assert.Equal("document_search", await command.ExecuteScalarAsync());
    }

    [Fact]
    public void ResolveInsideRoot_RejectsEscapingPath() =>
        Assert.Throws<InvalidOperationException>(() => ProjectFileSystem.ResolveInsideRoot(_root, "../escape.txt"));

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }
}
