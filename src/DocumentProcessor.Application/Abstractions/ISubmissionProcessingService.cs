using DocumentProcessor.Core.Jobs;

namespace DocumentProcessor.Application.Abstractions;

public interface ISubmissionProcessingService
{
    Task<SubmissionProcessingOutcome> ProcessAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default);
}

public sealed record SubmissionDocumentOutcome(
    string DocumentId,
    string OriginalRelativePath,
    string? SanitizedRelativePath,
    bool VerificationPassed,
    bool RequiresReview,
    string? Message);

public sealed record SubmissionProcessingOutcome(
    Guid JobId,
    IReadOnlyList<SubmissionDocumentOutcome> Documents,
    int UnsupportedCount,
    int DuplicateCount);
