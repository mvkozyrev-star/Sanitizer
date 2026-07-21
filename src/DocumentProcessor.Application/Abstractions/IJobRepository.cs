using DocumentProcessor.Core.Jobs;

namespace DocumentProcessor.Application.Abstractions;

public interface IJobRepository
{
    Task SaveAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default);
    Task<JobRecord> LoadAsync(string projectRoot, Guid jobId, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<JobRecord>> LoadResumableAsync(string projectRoot, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<JobRecord>> LoadAllAsync(string projectRoot, CancellationToken cancellationToken = default);
}
