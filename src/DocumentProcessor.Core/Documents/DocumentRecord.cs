namespace DocumentProcessor.Core.Documents;

public enum DocumentSupportStatus
{
    Supported,
    BasicExtractionOnly,
    UnsupportedForSanitization,
}

public sealed record DocumentRecord
{
    public required string DocumentId { get; init; }
    public required string OriginalRelativePath { get; init; }
    public required string SourceHash { get; init; }
    public required DocumentSupportStatus SupportStatus { get; init; }
    public string? DetectedMediaType { get; init; }
    public string? Revision { get; init; }
}

