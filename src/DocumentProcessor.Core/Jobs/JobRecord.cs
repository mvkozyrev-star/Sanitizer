namespace DocumentProcessor.Core.Jobs;

using DocumentProcessor.Core.Submissions;

public enum JobStatus
{
    Pending,
    Running,
    Completed,
    Failed,
    Skipped,
    Canceled,
}

public enum ProcessingStepKind
{
    DiscoverFiles,
    ValidateSource,
    CalculateHash,
    DetectDuplicates,
    CopyOriginals,
    IdentifyFormat,
    ExtractMetadata,
    ExtractContent,
    RenderPages,
    ExtractImages,
    PerformOcr,
    Classify,
    DetectReferences,
    Sanitize,
    GenerateOutputs,
    Verify,
    QueueForReview,
    UpdateCatalog,
}

public enum DocumentProgressStage
{
    Waiting,
    Validating,
    CopyingOriginal,
    Reading,
    Sanitizing,
    Verifying,
    AwaitingReview,
    Unsupported,
    Completed,
    Failed,
    Canceled,
}

public sealed record DocumentJobProgress
{
    public required string ProgressId { get; init; }
    public required string SourceRelativePath { get; init; }
    public string? DocumentId { get; init; }
    public DocumentProgressStage Stage { get; init; } = DocumentProgressStage.Waiting;
    public int PercentComplete { get; init; }
    public string StatusMessage { get; init; } = "Waiting";
    public DateTimeOffset UpdatedUtc { get; init; }
}

public sealed record JobStep
{
    public required ProcessingStepKind Kind { get; init; }
    public JobStatus Status { get; init; } = JobStatus.Pending;
    public int Attempt { get; init; }
    public DateTimeOffset? StartedUtc { get; init; }
    public DateTimeOffset? CompletedUtc { get; init; }
    public string? ErrorCode { get; init; }
}

public sealed record JobRecord
{
    public required Guid JobId { get; init; }
    public required Guid ProjectId { get; init; }
    public required string SubmissionName { get; init; }
    public required string SourcePath { get; init; }
    public SubmissionDefinition? Submission { get; init; }
    public JobStatus Status { get; init; } = JobStatus.Pending;
    public DateTimeOffset CreatedUtc { get; init; }
    public DateTimeOffset UpdatedUtc { get; init; }
    public IReadOnlyList<JobStep> Steps { get; init; } = CreateSteps();
    public IReadOnlyList<DocumentJobProgress> Documents { get; init; } = [];
    public string? FailureCode { get; init; }
    public string? FailureMessage { get; init; }

    public static JobRecord Create(Guid projectId, string submissionName, string sourcePath, TimeProvider? timeProvider = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(submissionName);
        ArgumentException.ThrowIfNullOrWhiteSpace(sourcePath);
        var now = (timeProvider ?? TimeProvider.System).GetUtcNow();
        return new JobRecord
        {
            JobId = Guid.NewGuid(),
            ProjectId = projectId,
            SubmissionName = submissionName.Trim(),
            SourcePath = Path.GetFullPath(sourcePath),
            CreatedUtc = now,
            UpdatedUtc = now,
        };
    }

    public static JobRecord Create(Guid projectId, SubmissionDefinition submission, TimeProvider? timeProvider = null)
    {
        ArgumentNullException.ThrowIfNull(submission);
        var now = (timeProvider ?? TimeProvider.System).GetUtcNow();
        return new JobRecord
        {
            JobId = Guid.NewGuid(),
            ProjectId = projectId,
            SubmissionName = submission.Metadata.Name,
            SourcePath = submission.Sources[0].Path,
            Submission = submission,
            CreatedUtc = now,
            UpdatedUtc = now,
        };
    }

    private static IReadOnlyList<JobStep> CreateSteps() =>
        Enum.GetValues<ProcessingStepKind>().Select(kind => new JobStep { Kind = kind }).ToArray();
}
