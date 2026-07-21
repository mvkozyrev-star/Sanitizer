namespace DocumentProcessor.Core.Sanitization;

public enum SanitizationAction
{
    Delete,
    Mask,
}

public enum SanitizationScope
{
    CurrentFile,
    Submission,
    Project,
}

[Flags]
public enum SanitizationTarget
{
    None = 0,
    DocumentContent = 1,
    DrawingsAndImages = 2,
    Metadata = 4,
    FileNames = 8,
    FolderNames = 16,
}

public sealed record SanitizationRule
{
    public required Guid RuleId { get; init; }
    public required string Find { get; init; }
    public required SanitizationAction Action { get; init; }
    public string? Replacement { get; init; }
    public bool MatchCase { get; init; }
    public bool WholeWord { get; init; } = true;
    public bool MatchVariations { get; init; }
    public SanitizationScope Scope { get; init; } = SanitizationScope.Submission;
    public string? CurrentFilePath { get; init; }
    public SanitizationTarget Targets { get; init; } = SanitizationTarget.DocumentContent;
    public bool IsEnabled { get; init; } = true;
    public int Precedence { get; init; }

    public static SanitizationRule Create(string find, SanitizationAction action, string? replacement = null) =>
        new()
        {
            RuleId = Guid.NewGuid(),
            Find = find,
            Action = action,
            Replacement = replacement,
        };
}

public enum PolicyIssueSeverity
{
    Warning,
    Error,
}

public sealed record PolicyValidationIssue(PolicyIssueSeverity Severity, string Code, string Message, Guid? RuleId = null);
