using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Core.Submissions;

public enum SubmissionSourceKind
{
    File,
    Folder,
}

public sealed record SubmissionSource
{
    public required string Path { get; init; }
    public required SubmissionSourceKind Kind { get; init; }
    public bool IncludeSubfolders { get; init; } = true;
}

public sealed record SubmissionMetadata
{
    public required string Name { get; init; }
    public string? ProjectPhase { get; init; }
    public string? Discipline { get; init; }
    public string? DocumentStatus { get; init; }
    public string? Revision { get; init; }
    public bool DetectRevision { get; init; } = true;
    public DateOnly? IssueDate { get; init; }
    public string? Notes { get; init; }
}

public sealed record SubmissionDefinition
{
    public required Guid SubmissionId { get; init; }
    public required SubmissionMetadata Metadata { get; init; }
    public required IReadOnlyList<SubmissionSource> Sources { get; init; }
    public IReadOnlyList<SanitizationRule> Rules { get; init; } = [];
    public DateTimeOffset CreatedUtc { get; init; }

    public static SubmissionDefinition Create(
        SubmissionMetadata metadata,
        IReadOnlyList<SubmissionSource> sources,
        IReadOnlyList<SanitizationRule> rules,
        TimeProvider? timeProvider = null)
    {
        ArgumentNullException.ThrowIfNull(metadata);
        ArgumentNullException.ThrowIfNull(sources);
        ArgumentNullException.ThrowIfNull(rules);
        ArgumentException.ThrowIfNullOrWhiteSpace(metadata.Name);
        if (sources.Count == 0)
        {
            throw new ArgumentException("Select at least one file or folder.", nameof(sources));
        }

        var missingSource = sources.FirstOrDefault(source =>
            source.Kind == SubmissionSourceKind.File ? !File.Exists(source.Path) : !Directory.Exists(source.Path));
        if (missingSource is not null)
        {
            throw new FileNotFoundException("A selected file or folder is no longer available.", missingSource.Path);
        }

        var policyIssues = new SanitizationPolicyValidator().Validate(rules);
        var error = policyIssues.FirstOrDefault(issue => issue.Severity == PolicyIssueSeverity.Error);
        if (error is not null)
        {
            throw new ArgumentException(error.Message, nameof(rules));
        }

        return new SubmissionDefinition
        {
            SubmissionId = Guid.NewGuid(),
            Metadata = metadata with { Name = metadata.Name.Trim() },
            Sources = sources.Select(source => source with { Path = Path.GetFullPath(source.Path) }).ToArray(),
            Rules = rules.ToArray(),
            CreatedUtc = (timeProvider ?? TimeProvider.System).GetUtcNow(),
        };
    }
}

