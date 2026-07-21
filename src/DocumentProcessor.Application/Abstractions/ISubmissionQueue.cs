using DocumentProcessor.Core.Jobs;

namespace DocumentProcessor.Application.Abstractions;

public interface ISubmissionQueue
{
    ValueTask<QueuedSubmission> EnqueueAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default);
    bool Cancel(Guid jobId);
}

public sealed record QueuedSubmission(Guid JobId, Task<SubmissionProcessingOutcome> Completion);

