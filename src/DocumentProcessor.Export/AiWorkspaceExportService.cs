using System.Text;
using System.Text.Json;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Storage;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Export;

public sealed record AiWorkspaceExportOptions(
    string DestinationParent,
    string? Purpose = null,
    string? ProjectSummary = null,
    IReadOnlySet<string>? Disciplines = null,
    bool IncludeVisuals = true,
    bool IncludeSuperseded = false);

public sealed record AiWorkspaceExportResult(string WorkspacePath, int DocumentCount, DateTimeOffset CreatedUtc);

public interface IAiWorkspaceExportService
{
    Task<IReadOnlyList<string>> GetAvailableDisciplinesAsync(
        string projectRoot,
        CancellationToken cancellationToken = default);

    Task<AiWorkspaceExportResult> ExportAsync(
        string projectRoot,
        AiWorkspaceExportOptions options,
        CancellationToken cancellationToken = default);
}

public sealed class AiWorkspaceExportService(
    IProjectRepository projects,
    IProjectPolicyRepository policies,
    TextSanitizationEngine sanitizer,
    TextProhibitedTermVerifier verifier,
    AtomicFileWriter writer) : IAiWorkspaceExportService
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);

    public async Task<IReadOnlyList<string>> GetAvailableDisciplinesAsync(
        string projectRoot,
        CancellationToken cancellationToken = default) =>
        (await LoadApprovedCatalogAsync(projectRoot, cancellationToken))
            .Select(record => record.Discipline?.Trim())
            .Where(discipline => !string.IsNullOrWhiteSpace(discipline))
            .Select(discipline => discipline!)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(discipline => discipline, StringComparer.OrdinalIgnoreCase)
            .ToArray();

    public async Task<AiWorkspaceExportResult> ExportAsync(
        string projectRoot,
        AiWorkspaceExportOptions options,
        CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(options.DestinationParent);
        var parent = Path.GetFullPath(options.DestinationParent);
        if (!Directory.Exists(parent))
        {
            throw new DirectoryNotFoundException("The selected destination folder is not available.");
        }

        var project = await projects.OpenAsync(projectRoot, cancellationToken);
        var activeRules = (await policies.LoadAsync(projectRoot, cancellationToken)).Where(rule => rule.IsEnabled).ToArray();
        var exportedProjectName = sanitizer.Sanitize(project.DisplayName, activeRules,
            SanitizationTarget.DocumentContent | SanitizationTarget.Metadata | SanitizationTarget.FileNames | SanitizationTarget.FolderNames).Content;
        var exportName = NormalizeName($"{exportedProjectName} - AI Workspace");
        var destination = Path.Combine(parent, exportName);
        if (Directory.Exists(destination) || File.Exists(destination))
        {
            throw new IOException("An AI workspace with this name already exists in the selected destination.");
        }

        var staging = Path.Combine(parent, $".{exportName}.{Guid.NewGuid():N}.partial");
        Directory.CreateDirectory(staging);
        try
        {
            var records = (await LoadApprovedCatalogAsync(projectRoot, cancellationToken))
                .Where(record => options.IncludeSuperseded || !record.IsSuperseded)
                .Where(record => options.Disciplines is null || options.Disciplines.Count == 0 || (record.Discipline is not null && options.Disciplines.Contains(record.Discipline)))
                .ToArray();
            if (records.Length == 0)
            {
                throw new InvalidOperationException("Approve at least one verified document before preparing an AI workspace.");
            }

            Directory.CreateDirectory(Path.Combine(staging, "documents"));
            Directory.CreateDirectory(Path.Combine(staging, "index"));
            Directory.CreateDirectory(Path.Combine(staging, "drawings"));
            var exportedRecords = new List<CatalogRecord>(records.Length);
            foreach (var record in records)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var source = ProjectFileSystem.ResolveInsideRoot(projectRoot, record.MarkdownPath);
                if (!File.Exists(source))
                {
                    throw new InvalidDataException($"Approved document {record.DocumentId} is missing its sanitized output.");
                }

                File.Copy(source, Path.Combine(staging, "documents", $"{NormalizeName(record.DocumentId)}.md"));
                var exportedVisualPaths = new List<string>();
                foreach (var visualRelativePath in options.IncludeVisuals ? record.SanitizedVisualPaths : [])
                {
                    var visualSource = ProjectFileSystem.ResolveInsideRoot(projectRoot, visualRelativePath);
                    if (!File.Exists(visualSource)) throw new InvalidDataException($"Approved document {record.DocumentId} is missing a sanitized visual page.");
                    var visualDirectory = Path.Combine(staging, "drawings", NormalizeName(record.DocumentId));
                    Directory.CreateDirectory(visualDirectory);
                    var visualName = NormalizeName(Path.GetFileName(visualSource));
                    File.Copy(visualSource, Path.Combine(visualDirectory, visualName));
                    exportedVisualPaths.Add($"drawings/{NormalizeName(record.DocumentId)}/{visualName}");
                }
                var safeSourcePath = string.IsNullOrWhiteSpace(record.SourceRelativePath) ? null : sanitizer.Sanitize(
                    record.SourceRelativePath, activeRules, SanitizationTarget.FileNames | SanitizationTarget.FolderNames).Content;
                exportedRecords.Add(record with { MarkdownPath = $"documents/{NormalizeName(record.DocumentId)}.md", SanitizedVisualPaths = exportedVisualPaths.ToArray(), SourceRelativePath = safeSourcePath });
            }

            var catalogJsonl = string.Join('\n', exportedRecords.Select(record => JsonSerializer.Serialize(record, JsonOptions))) + "\n";
            await writer.WriteAllTextAsync(Path.Combine(staging, "index", "catalog.jsonl"), catalogJsonl, cancellationToken);
            var relationshipsSource = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/relationships.jsonl");
            var relationships = File.Exists(relationshipsSource)
                ? await File.ReadAllTextAsync(relationshipsSource, cancellationToken)
                : string.Empty;
            await writer.WriteAllTextAsync(Path.Combine(staging, "index", "relationships.jsonl"), relationships, cancellationToken);

            var projectIndex = BuildProjectIndex(exportedProjectName, records);
            await writer.WriteAllTextAsync(Path.Combine(staging, "PROJECT_INDEX.md"), projectIndex, cancellationToken);
            await writer.WriteAllTextAsync(Path.Combine(staging, "START_HERE.md"), BuildStartHere(exportedProjectName, options, records.Length), cancellationToken);
            await writer.WriteAllTextAsync(Path.Combine(staging, "SYSTEM_OVERVIEW.md"), BuildOverview(options), cancellationToken);
            await writer.WriteAllTextAsync(Path.Combine(staging, "AGENTS.md"), BuildAgentInstructions(), cancellationToken);

            await VerifyTreeAsync(staging, activeRules, cancellationToken);
            Directory.Move(staging, destination);
            return new AiWorkspaceExportResult(destination, records.Length, DateTimeOffset.UtcNow);
        }
        catch
        {
            if (Directory.Exists(staging))
            {
                Directory.Delete(staging, recursive: true);
            }

            throw;
        }
    }

    private static async Task<IReadOnlyList<CatalogRecord>> LoadApprovedCatalogAsync(string projectRoot, CancellationToken cancellationToken)
    {
        var path = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.jsonl");
        if (!File.Exists(path))
        {
            return [];
        }

        var records = new Dictionary<string, CatalogRecord>(StringComparer.OrdinalIgnoreCase);
        foreach (var line in await File.ReadAllLinesAsync(path, cancellationToken))
        {
            if (string.IsNullOrWhiteSpace(line))
            {
                continue;
            }

            var record = JsonSerializer.Deserialize<CatalogRecord>(line, JsonOptions)
                ?? throw new InvalidDataException("The portable catalog contains an invalid record.");
            if (record.ApprovalStatus.Equals("approved", StringComparison.OrdinalIgnoreCase) &&
                record.SanitizationStatus.Equals("verified", StringComparison.OrdinalIgnoreCase))
            {
                records[record.DocumentId] = record;
            }
        }

        return records.Values.OrderBy(record => record.DocumentId, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    private async Task VerifyTreeAsync(string staging, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken)
    {
        var contentRules = rules.Where(rule => (rule.Targets & (SanitizationTarget.DocumentContent | SanitizationTarget.Metadata)) != 0).ToArray();
        var pathRules = rules.Where(rule => (rule.Targets & (SanitizationTarget.FileNames | SanitizationTarget.FolderNames)) != 0).ToArray();
        foreach (var path in Directory.EnumerateFiles(staging, "*", SearchOption.AllDirectories))
        {
            cancellationToken.ThrowIfCancellationRequested();
            var relative = Path.GetRelativePath(staging, path).Replace('\\', '/');
            if (!verifier.Verify(relative, pathRules).Passed)
            {
                throw new InvalidOperationException("Export was blocked because a prohibited term remains in an exported file or folder name.");
            }

            if (Path.GetExtension(path) is ".md" or ".jsonl" or ".txt" or ".csv")
            {
                var text = await File.ReadAllTextAsync(path, cancellationToken);
                if (!verifier.Verify(text, contentRules).Passed)
                {
                    throw new InvalidOperationException("Export was blocked because a prohibited term remains in generated content or an index.");
                }
            }
        }
    }

    private static string BuildProjectIndex(string projectName, IReadOnlyList<CatalogRecord> records)
    {
        var builder = new StringBuilder($"# {projectName}\n\n## Approved documents\n\n");
        foreach (var record in records)
        {
            builder.Append("- [").Append(record.DocumentId).Append("](documents/").Append(NormalizeName(record.DocumentId)).Append(".md)");
            if (!string.IsNullOrWhiteSpace(record.Revision))
            {
                builder.Append(" — revision ").Append(record.Revision);
            }
            builder.AppendLine();
        }
        return builder.ToString();
    }

    private static string BuildStartHere(string projectName, AiWorkspaceExportOptions options, int count) =>
        $"# {projectName}\n\nThis workspace contains {count} approved, locally sanitized document(s).\n\n" +
        $"Purpose: {CleanUserText(options.Purpose, "Not specified")}\n\n" +
        "Start with `PROJECT_INDEX.md`, then follow the catalog and relationships before searching broadly.\n";

    private static string BuildOverview(AiWorkspaceExportOptions options) =>
        $"# System overview\n\n{CleanUserText(options.ProjectSummary, "No project summary was supplied. Use the approved documents as the source of truth.")}\n";

    private static string BuildAgentInstructions() => """
        # Instructions for Codex

        1. Start with `PROJECT_INDEX.md` and `index/catalog.jsonl`.
        2. Follow relationships before broad file searches.
        3. Use only included approved sanitized sources.
        4. Cite document ID, revision, section, and page or sheet when available.
        5. Prefer the current approved revision.
        6. Report revision conflicts rather than silently choosing.
        7. Never invent missing requirements, setpoints, sequences, or safety constraints.
        8. Keep generated output separate from this source documentation.
        """;

    private static string CleanUserText(string? value, string fallback) =>
        string.IsNullOrWhiteSpace(value) ? fallback : value.Replace("\0", string.Empty).Trim();

    private static string NormalizeName(string value)
    {
        var invalid = Path.GetInvalidFileNameChars().ToHashSet();
        var normalized = new string(value.Select(character => invalid.Contains(character) ? '_' : character).ToArray()).Trim().TrimEnd('.', ' ');
        return string.IsNullOrWhiteSpace(normalized) ? "AI Workspace" : normalized;
    }

    private sealed record CatalogRecord
    {
        public required string DocumentId { get; init; }
        public required string Title { get; init; }
        public required string ApprovalStatus { get; init; }
        public required string SanitizationStatus { get; init; }
        public required string MarkdownPath { get; init; }
        public required string SourceHash { get; init; }
        public string? Revision { get; init; }
        public string? SourceRelativePath { get; init; }
        public string[] SanitizedVisualPaths { get; init; } = [];
        public string? Discipline { get; init; }
        public bool IsSuperseded { get; init; }
    }
}
