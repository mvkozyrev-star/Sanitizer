using System.Text.Json;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Projects;

namespace DocumentProcessor.Storage.Projects;

public sealed class ProjectFileSystem : IProjectRepository
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        WriteIndented = true,
    };

    private readonly AtomicFileWriter _writer;

    public ProjectFileSystem(AtomicFileWriter? writer = null) => _writer = writer ?? new AtomicFileWriter();

    public async Task<ProjectManifest> CreateAsync(string parentDirectory, string projectName, CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(parentDirectory);
        var manifest = ProjectManifest.Create(projectName);
        var root = Path.Combine(Path.GetFullPath(parentDirectory), manifest.DisplayName);
        if (Directory.Exists(root) || File.Exists(root))
        {
            throw new IOException("A file or folder already uses that project name.");
        }

        Directory.CreateDirectory(root);
        try
        {
            foreach (var relativeDirectory in ProjectLayout.RequiredDirectories)
            {
                Directory.CreateDirectory(ResolveInsideRoot(root, relativeDirectory));
            }

            var json = JsonSerializer.Serialize(manifest, JsonOptions);
            await _writer.WriteAllTextAsync(Path.Combine(root, ProjectLayout.ManifestFile), json, cancellationToken);
            await _writer.WriteAllTextAsync(Path.Combine(root, "index", "catalog.jsonl"), string.Empty, cancellationToken);
            await _writer.WriteAllTextAsync(Path.Combine(root, "index", "relationships.jsonl"), string.Empty, cancellationToken);
            await _writer.WriteAllTextAsync(Path.Combine(root, "index", "terminology.md"), "# Project terminology\n", cancellationToken);
            await _writer.WriteAllTextAsync(Path.Combine(root, "index", "project-index.md"), $"# {manifest.DisplayName}\n", cancellationToken);
            return manifest;
        }
        catch
        {
            Directory.Delete(root, recursive: true);
            throw;
        }
    }

    public async Task<ProjectManifest> OpenAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var path = ResolveInsideRoot(projectRoot, ProjectLayout.ManifestFile);
        await using var stream = File.OpenRead(path);
        var manifest = await JsonSerializer.DeserializeAsync<ProjectManifest>(stream, JsonOptions, cancellationToken);
        return manifest ?? throw new InvalidDataException("The project file is empty or invalid.");
    }

    public Task SaveAsync(string projectRoot, ProjectManifest project, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(project);
        return _writer.WriteAllTextAsync(
            ResolveInsideRoot(projectRoot, ProjectLayout.ManifestFile),
            JsonSerializer.Serialize(project, JsonOptions),
            cancellationToken);
    }

    public static string ResolveInsideRoot(string root, string relativePath)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(root);
        ArgumentException.ThrowIfNullOrWhiteSpace(relativePath);
        if (Path.IsPathRooted(relativePath))
        {
            throw new ArgumentException("Project paths must be relative.", nameof(relativePath));
        }

        var fullRoot = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var candidate = Path.GetFullPath(Path.Combine(fullRoot, relativePath));
        if (!candidate.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("The path leaves the project folder.");
        }

        return candidate;
    }
}
