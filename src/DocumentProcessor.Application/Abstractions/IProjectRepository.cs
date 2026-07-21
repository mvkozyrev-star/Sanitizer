using DocumentProcessor.Core.Projects;

namespace DocumentProcessor.Application.Abstractions;

public interface IProjectRepository
{
    Task<ProjectManifest> CreateAsync(string parentDirectory, string name, CancellationToken cancellationToken = default);
    Task<ProjectManifest> OpenAsync(string projectRoot, CancellationToken cancellationToken = default);
    Task SaveAsync(string projectRoot, ProjectManifest project, CancellationToken cancellationToken = default);
}
