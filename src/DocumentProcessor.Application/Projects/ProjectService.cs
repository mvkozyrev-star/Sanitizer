using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Projects;

namespace DocumentProcessor.Application.Projects;

public sealed class ProjectService(IProjectRepository projects)
{
    public Task<ProjectManifest> CreateAsync(string parentDirectory, string name, CancellationToken cancellationToken = default) =>
        projects.CreateAsync(parentDirectory, name, cancellationToken);

    public Task<ProjectManifest> OpenAsync(string projectRoot, CancellationToken cancellationToken = default) =>
        projects.OpenAsync(projectRoot, cancellationToken);

    public async Task<ProjectManifest> RenameAsync(string projectRoot, string name, CancellationToken cancellationToken = default)
    {
        var current = await projects.OpenAsync(projectRoot, cancellationToken);
        var updated = current with { Name = ProjectName.Validate(name), UpdatedUtc = DateTimeOffset.UtcNow };
        await projects.SaveAsync(projectRoot, updated, cancellationToken);
        return updated;
    }

    public async Task<ProjectManifest> SetArchivedAsync(string projectRoot, bool archived, CancellationToken cancellationToken = default)
    {
        var current = await projects.OpenAsync(projectRoot, cancellationToken);
        var updated = current with { IsArchived = archived, UpdatedUtc = DateTimeOffset.UtcNow };
        await projects.SaveAsync(projectRoot, updated, cancellationToken);
        return updated;
    }
}
