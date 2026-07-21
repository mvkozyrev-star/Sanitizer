namespace DocumentProcessor.Storage.Projects;

public static class ProjectLayout
{
    public const string ManifestFile = "project.json";

    public static IReadOnlyList<string> RequiredDirectories { get; } =
    [
        "originals",
        "working/extracted-text",
        "working/rendered-pages",
        "working/extracted-images",
        "working/ocr",
        "working/jobs",
        "working/quarantine",
        "working/archive",
        "review/pending",
        "review/flagged",
        "review/reports",
        "sanitized/documents",
        "sanitized/drawings",
        "sanitized/images",
        "index",
        "exports",
        "logs",
    ];
}
