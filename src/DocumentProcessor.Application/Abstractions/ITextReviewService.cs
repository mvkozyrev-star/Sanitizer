namespace DocumentProcessor.Application.Abstractions;

public interface ITextReviewService
{
    Task<IReadOnlyList<PendingReviewDocument>> GetPendingAsync(string projectRoot, CancellationToken cancellationToken = default);
    Task<ReviewDocumentContent> LoadContentAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<ReviewOccurrence>> GetOccurrencesAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default);
    Task RestoreOccurrenceAsync(string projectRoot, string reviewId, Guid ruleId, int sourceStart, bool applyToMatchingOccurrences, CancellationToken cancellationToken = default);
    Task ApproveAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default);
    Task RejectAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default);
    Task<int> ApproveAllVerifiedAsync(string projectRoot, CancellationToken cancellationToken = default);
    Task AddVisualRedactionAsync(string projectRoot, string reviewId, int pageNumber, double leftPercent, double topPercent, double widthPercent, double heightPercent, string? replacement, CancellationToken cancellationToken = default);
}

public sealed record PendingReviewDocument(
    string ReviewId,
    string DocumentId,
    bool TextVerificationPassed,
    bool AllSelectedTargetsVerified,
    string StatusMessage)
{
    public bool CanApprove => TextVerificationPassed && AllSelectedTargetsVerified;
}

public sealed record ReviewDocumentContent(
    string ReviewId,
    string DocumentId,
    string OriginalContent,
    string SanitizedContent,
    IReadOnlyList<string>? OriginalVisualPaths = null,
    IReadOnlyList<string>? SanitizedVisualPaths = null);

public sealed record ReviewOccurrence(
    Guid RuleId,
    int SourceStart,
    int SourceLength,
    string Action,
    string? Replacement,
    bool IsRestored);
