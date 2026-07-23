using System.Text.Json;
using DocumentProcessor.Export;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Storage;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Export.Tests;

public sealed class AiWorkspaceExportTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"workspace-export-{Guid.NewGuid():N}");
    public AiWorkspaceExportTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task PublishesOnlyApprovedCatalogDocumentsWithInstructions()
    {
        var projects = new ProjectFileSystem();
        await projects.CreateAsync(_root, "Plant Project");
        var projectRoot = Path.Combine(_root, "Plant Project");
        await File.WriteAllTextAsync(Path.Combine(projectRoot, "sanitized", "documents", "DOC-1.md"), "Approved CHWP-1 content");
        await File.WriteAllTextAsync(Path.Combine(projectRoot, "index", "catalog.jsonl"), JsonSerializer.Serialize(new
        {
            documentId = "DOC-1",
            title = "DOC-1",
            approvalStatus = "approved",
            sanitizationStatus = "verified",
            markdownPath = "sanitized/documents/DOC-1.md",
            sourceHash = "sha256:test",
        }) + "\n");
        var destination = Directory.CreateDirectory(Path.Combine(_root, "destination")).FullName;
        var service = CreateService(projects);

        var result = await service.ExportAsync(projectRoot, new AiWorkspaceExportOptions(destination, "Review"));

        Assert.Equal(1, result.DocumentCount);
        Assert.True(File.Exists(Path.Combine(result.WorkspacePath, "AGENTS.md")));
        Assert.Equal("Approved CHWP-1 content", await File.ReadAllTextAsync(Path.Combine(result.WorkspacePath, "documents", "DOC-1.md")));
        Assert.Empty(Directory.GetDirectories(destination, "*.partial", SearchOption.TopDirectoryOnly));
    }

    [Fact]
    public async Task MissingApprovedOutputFailsWithoutPublishingPartialTree()
    {
        var projects = new ProjectFileSystem();
        await projects.CreateAsync(_root, "Broken Project");
        var projectRoot = Path.Combine(_root, "Broken Project");
        await File.WriteAllTextAsync(Path.Combine(projectRoot, "index", "catalog.jsonl"), JsonSerializer.Serialize(new
        {
            documentId = "DOC-1",
            title = "DOC-1",
            approvalStatus = "approved",
            sanitizationStatus = "verified",
            markdownPath = "sanitized/documents/missing.md",
            sourceHash = "sha256:test",
        }) + "\n");
        var destination = Directory.CreateDirectory(Path.Combine(_root, "destination-broken")).FullName;

        await Assert.ThrowsAsync<InvalidDataException>(() => CreateService(projects).ExportAsync(projectRoot, new AiWorkspaceExportOptions(destination)));
        Assert.Empty(Directory.EnumerateFileSystemEntries(destination));
    }

    [Fact]
    public async Task AvailableDisciplinesAreDistinctSortedAndLimitedToApprovedVerifiedDocuments()
    {
        var projects = new ProjectFileSystem();
        await projects.CreateAsync(_root, "Discipline Project");
        var projectRoot = Path.Combine(_root, "Discipline Project");
        var records = new[]
        {
            new { documentId = "DOC-1", title = "DOC-1", approvalStatus = "approved", sanitizationStatus = "verified", markdownPath = "sanitized/documents/1.md", sourceHash = "sha256:1", discipline = "Mechanical" },
            new { documentId = "DOC-2", title = "DOC-2", approvalStatus = "approved", sanitizationStatus = "verified", markdownPath = "sanitized/documents/2.md", sourceHash = "sha256:2", discipline = "controls" },
            new { documentId = "DOC-3", title = "DOC-3", approvalStatus = "approved", sanitizationStatus = "verified", markdownPath = "sanitized/documents/3.md", sourceHash = "sha256:3", discipline = " mechanical " },
            new { documentId = "DOC-4", title = "DOC-4", approvalStatus = "rejected", sanitizationStatus = "verified", markdownPath = "sanitized/documents/4.md", sourceHash = "sha256:4", discipline = "Electrical" },
            new { documentId = "DOC-5", title = "DOC-5", approvalStatus = "approved", sanitizationStatus = "pending", markdownPath = "sanitized/documents/5.md", sourceHash = "sha256:5", discipline = "Process" },
        };
        await File.WriteAllTextAsync(
            Path.Combine(projectRoot, "index", "catalog.jsonl"),
            string.Join('\n', records.Select(record => JsonSerializer.Serialize(record))) + "\n");

        var disciplines = await CreateService(projects).GetAvailableDisciplinesAsync(projectRoot);

        Assert.Equal(["controls", "Mechanical"], disciplines);
    }

    private static AiWorkspaceExportService CreateService(ProjectFileSystem projects) => new(
        projects, new JsonProjectPolicyStore(new AtomicFileWriter()), new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter());
    public void Dispose() { if (Directory.Exists(_root)) Directory.Delete(_root, true); }
}
