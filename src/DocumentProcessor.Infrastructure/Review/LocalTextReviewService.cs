using System.Text.Json;
using System.Text;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Documents;
using DocumentProcessor.Storage;
using DocumentProcessor.Storage.Jobs;
using DocumentProcessor.Storage.Projects;
using DocumentProcessor.Storage.Catalog;

namespace DocumentProcessor.Infrastructure.Review;

public sealed class LocalTextReviewService(
    JsonJobStore jobs,
    TextSanitizationEngine sanitizer,
    TextProhibitedTermVerifier verifier,
    AtomicFileWriter writer,
    CatalogDatabase? catalog = null,
    IVisualSanitizationService? visualSanitizer = null) : ITextReviewService
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    public async Task<IReadOnlyList<PendingReviewDocument>> GetPendingAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var pendingDirectory = ProjectFileSystem.ResolveInsideRoot(projectRoot, "review/pending");
        if (!Directory.Exists(pendingDirectory))
        {
            return [];
        }

        var documents = new List<PendingReviewDocument>();
        foreach (var path in Directory.EnumerateFiles(pendingDirectory, "*.json", SearchOption.TopDirectoryOnly))
        {
            cancellationToken.ThrowIfCancellationRequested();
            var report = await LoadReportAsync(path, cancellationToken);
            documents.Add(new PendingReviewDocument(
                report.ReviewId,
                report.DocumentId,
                report.TextVerificationPassed,
                report.AllSelectedTargetsVerified,
                report.TextVerificationPassed && report.AllSelectedTargetsVerified
                    ? "Independent verification passed. Compare both versions before approval."
                    : "Approval is blocked because verification failed or a selected target is not supported yet."));
        }

        return documents.OrderBy(document => document.DocumentId, StringComparer.Ordinal).ToArray();
    }

    public async Task<ReviewDocumentContent> LoadContentAsync(
        string projectRoot,
        string reviewId,
        CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        var original = await File.ReadAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, report.ExtractedRelativePath), cancellationToken);
        var sanitized = await File.ReadAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, report.SanitizedRelativePath), cancellationToken);
        return new ReviewDocumentContent(
            reviewId,
            report.DocumentId,
            original,
            sanitized,
            report.OriginalVisualRelativePaths.Select(path => ProjectFileSystem.ResolveInsideRoot(projectRoot, path)).ToArray(),
            report.SanitizedVisualRelativePaths.Select(path => ProjectFileSystem.ResolveInsideRoot(projectRoot, path)).ToArray());
    }

    public async Task<IReadOnlyList<ReviewOccurrence>> GetOccurrencesAsync(
        string projectRoot,
        string reviewId,
        CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        var restored = report.SafeExclusions.ToHashSet();
        var job = await jobs.LoadAsync(projectRoot, report.JobId, cancellationToken);
        var replacements = job.Submission?.Rules.ToDictionary(rule => rule.RuleId, rule => rule.Replacement)
            ?? new Dictionary<Guid, string?>();
        return report.Occurrences.Select(occurrence => new ReviewOccurrence(
            occurrence.RuleId,
            occurrence.Start,
            occurrence.SourceLength,
            occurrence.Action.ToString(),
            replacements.GetValueOrDefault(occurrence.RuleId),
            restored.Contains(new SanitizationExclusion(occurrence.RuleId, occurrence.Start)))).ToArray();
    }

    public async Task RestoreOccurrenceAsync(
        string projectRoot,
        string reviewId,
        Guid ruleId,
        int sourceStart,
        bool applyToMatchingOccurrences,
        CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        var selected = report.Occurrences.FirstOrDefault(occurrence => occurrence.RuleId == ruleId && occurrence.Start == sourceStart)
            ?? throw new InvalidOperationException("The selected occurrence is no longer available.");
        var exclusions = report.SafeExclusions.ToHashSet();
        foreach (var occurrence in report.Occurrences.Where(occurrence =>
                     occurrence.RuleId == selected.RuleId && (applyToMatchingOccurrences || occurrence.Start == selected.Start)))
        {
            exclusions.Add(new SanitizationExclusion(occurrence.RuleId, occurrence.Start));
        }

        var job = await jobs.LoadAsync(projectRoot, report.JobId, cancellationToken);
        if (job.Submission is null)
        {
            throw new InvalidDataException("The submission policy is missing from the durable job.");
        }

        var rules = job.Submission.Rules.Where(rule => report.VerificationRuleIds.Contains(rule.RuleId)).ToArray();
        var extracted = await File.ReadAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, report.ExtractedRelativePath), cancellationToken);
        var textTargets = SanitizationTarget.DocumentContent | SanitizationTarget.Metadata;
        var regenerated = sanitizer.Sanitize(extracted, rules, textTargets, exclusions);
        var verification = verifier.Verify(regenerated.Content, rules, textTargets, regenerated.PreservedOccurrences);
        await writer.WriteAllTextAsync(
            ProjectFileSystem.ResolveInsideRoot(projectRoot, report.SanitizedRelativePath),
            regenerated.Content,
            cancellationToken);

        var updated = report with
        {
            SafeExclusions = [.. exclusions],
            AllowedFindings = [.. regenerated.PreservedOccurrences],
            TextVerificationPassed = verification.Passed,
            ProhibitedTermFindingCount = verification.Findings.Count,
        };
        await writer.WriteAllTextAsync(GetPendingPath(projectRoot, reviewId), JsonSerializer.Serialize(updated, JsonOptions), cancellationToken);
    }

    public async Task ApproveAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        if (!report.TextVerificationPassed || !report.AllSelectedTargetsVerified)
        {
            throw new InvalidOperationException("Approval is blocked until every selected target passes verification.");
        }

        var job = await jobs.LoadAsync(projectRoot, report.JobId, cancellationToken);
        if (job.Submission is null)
        {
            throw new InvalidDataException("The submission policy is missing from the durable job.");
        }

        var sanitizedPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, report.SanitizedRelativePath);
        var sanitized = await File.ReadAllTextAsync(sanitizedPath, cancellationToken);
        var applicableRules = job.Submission.Rules.Where(rule => report.VerificationRuleIds.Contains(rule.RuleId)).ToArray();
        var extracted = await File.ReadAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, report.ExtractedRelativePath), cancellationToken);
        var textTargets = SanitizationTarget.DocumentContent | SanitizationTarget.Metadata;
        var regenerated = sanitizer.Sanitize(extracted, applicableRules, textTargets, report.SafeExclusions.ToHashSet());
        if (!string.Equals(sanitized, regenerated.Content, StringComparison.Ordinal))
        {
            throw new InvalidOperationException("Approval is blocked because the generated document changed outside the review workflow.");
        }

        var verification = verifier.Verify(sanitized, applicableRules, textTargets, regenerated.PreservedOccurrences);
        if (!verification.Passed)
        {
            throw new InvalidOperationException("Approval is blocked because a prohibited term remains in the generated document.");
        }

        var documentId = report.DocumentId;
        var completedReport = report with { ApprovalStatus = "approved", DecisionUtc = DateTimeOffset.UtcNow };
        await writer.WriteAllTextAsync(
            ProjectFileSystem.ResolveInsideRoot(projectRoot, $"review/reports/{reviewId}.json"),
            JsonSerializer.Serialize(completedReport, JsonOptions),
            cancellationToken);

        var catalogPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.jsonl");
        var existingCatalog = File.Exists(catalogPath) ? await File.ReadAllTextAsync(catalogPath, cancellationToken) : string.Empty;
        existingCatalog = RemoveCatalogRecord(existingCatalog, documentId);
        var catalogRecord = JsonSerializer.Serialize(new
        {
            documentId,
            title = documentId,
            documentType = report.DetectedFormat?.ToLowerInvariant() ?? "document",
            discipline = report.Discipline,
            revision = report.Revision,
            approvalStatus = "approved",
            sanitizationStatus = "verified",
            markdownPath = report.SanitizedRelativePath.Replace('\\', '/'),
            sourceHash = report.SourceHash,
            sourceRelativePath = report.SourceSubmissionPath,
            sanitizedVisualPaths = report.SanitizedVisualRelativePaths,
            pageOrSheetCount = report.PageOrSheetCount,
            tags = ExtractTags(sanitized),
        });
        await writer.WriteAllTextAsync(catalogPath, $"{existingCatalog.TrimEnd()}\n{catalogRecord}\n".TrimStart('\n'), cancellationToken);
        await RebuildPortableIndexesAsync(projectRoot, cancellationToken);
        if (catalog is not null)
        {
            await catalog.RebuildProjectAsync(projectRoot, cancellationToken);
        }
        await jobs.SaveAsync(projectRoot, job with
        {
            UpdatedUtc = DateTimeOffset.UtcNow,
            Documents = job.Documents.Select(document => document.DocumentId == documentId
                ? document with { Stage = DocumentProcessor.Core.Jobs.DocumentProgressStage.Completed, PercentComplete = 100, StatusMessage = "Approved for AI workspace", UpdatedUtc = DateTimeOffset.UtcNow }
                : document).ToArray(),
        }, cancellationToken);
        File.Delete(GetPendingPath(projectRoot, reviewId));
    }

    public async Task RejectAsync(string projectRoot, string reviewId, CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        var documentId = report.DocumentId;
        var rejected = report with { ApprovalStatus = "rejected", DecisionUtc = DateTimeOffset.UtcNow };
        await writer.WriteAllTextAsync(
            ProjectFileSystem.ResolveInsideRoot(projectRoot, $"review/flagged/{reviewId}.json"),
            JsonSerializer.Serialize(rejected, JsonOptions),
            cancellationToken);
        File.Delete(GetPendingPath(projectRoot, reviewId));
    }

    public async Task<int> ApproveAllVerifiedAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var pending = await GetPendingAsync(projectRoot, cancellationToken);
        var approved = 0;
        foreach (var document in pending.Where(document => document.CanApprove))
        {
            await ApproveAsync(projectRoot, document.ReviewId, cancellationToken);
            approved++;
        }
        return approved;
    }

    public async Task AddVisualRedactionAsync(
        string projectRoot,
        string reviewId,
        int pageNumber,
        double leftPercent,
        double topPercent,
        double widthPercent,
        double heightPercent,
        string? replacement,
        CancellationToken cancellationToken = default)
    {
        var report = await FindPendingReportAsync(projectRoot, reviewId, cancellationToken);
        if (visualSanitizer is null || !visualSanitizer.IsAvailable) throw new NotSupportedException("Local OCR is not available, so this visual change cannot be independently verified.");
        if (pageNumber < 1 || pageNumber > report.SanitizedVisualRelativePaths.Length) throw new ArgumentOutOfRangeException(nameof(pageNumber));
        var job = await jobs.LoadAsync(projectRoot, report.JobId, cancellationToken);
        var rules = job.Submission?.Rules.Where(rule => report.VerificationRuleIds.Contains(rule.RuleId)).ToArray()
            ?? throw new InvalidDataException("The saved submission policy is missing.");
        var path = ProjectFileSystem.ResolveInsideRoot(projectRoot, report.SanitizedVisualRelativePaths[pageNumber - 1]);
        var result = await visualSanitizer.RedactRegionAsync(
            await File.ReadAllBytesAsync(path, cancellationToken), leftPercent / 100, topPercent / 100, widthPercent / 100, heightPercent / 100, replacement, rules, cancellationToken);
        var temporary = $"{path}.{Guid.NewGuid():N}.tmp";
        try { await File.WriteAllBytesAsync(temporary, result.SanitizedPng, cancellationToken); File.Move(temporary, path, true); }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
        var visualVerification = report.VisualVerificationPassed.Length == report.SanitizedVisualRelativePaths.Length
            ? report.VisualVerificationPassed.ToArray() : Enumerable.Repeat(false, report.SanitizedVisualRelativePaths.Length).ToArray();
        visualVerification[pageNumber - 1] = result.VerificationPassed;
        var updated = report with { VisualVerificationPassed = visualVerification, AllSelectedTargetsVerified = visualVerification.All(value => value) };
        await writer.WriteAllTextAsync(GetPendingPath(projectRoot, reviewId), JsonSerializer.Serialize(updated, JsonOptions), cancellationToken);
    }

    private static async Task<ReviewReport> FindPendingReportAsync(string projectRoot, string reviewId, CancellationToken cancellationToken)
    {
        if (reviewId.Any(character => !char.IsLetterOrDigit(character) && character != '-'))
        {
            throw new ArgumentException("The review identifier is invalid.", nameof(reviewId));
        }

        var path = GetPendingPath(projectRoot, reviewId);
        if (!File.Exists(path))
        {
            throw new FileNotFoundException("The review item is no longer pending.", path);
        }

        return await LoadReportAsync(path, cancellationToken);
    }

    private static string GetPendingPath(string projectRoot, string reviewId) =>
        ProjectFileSystem.ResolveInsideRoot(projectRoot, $"review/pending/{reviewId}.json");

    private static async Task<ReviewReport> LoadReportAsync(string path, CancellationToken cancellationToken)
    {
        await using var stream = File.OpenRead(path);
        return await JsonSerializer.DeserializeAsync<ReviewReport>(stream, JsonOptions, cancellationToken)
            ?? throw new InvalidDataException("The review report is invalid.");
    }

    private sealed record ReviewReport
    {
        public required Guid JobId { get; init; }
        public required string ReviewId { get; init; }
        public required string DocumentId { get; init; }
        public required string SourceHash { get; init; }
        public required string OriginalRelativePath { get; init; }
        public required string ExtractedRelativePath { get; init; }
        public required string SanitizedRelativePath { get; init; }
        public string[] SanitizedVisualRelativePaths { get; init; } = [];
        public string[] OriginalVisualRelativePaths { get; init; } = [];
        public bool[] VisualVerificationPassed { get; init; } = [];
        public string? SourceSubmissionPath { get; init; }
        public string? DetectedFormat { get; init; }
        public int PageOrSheetCount { get; init; } = 1;
        public string? Revision { get; init; }
        public string? Discipline { get; init; }
        public string? DocumentStatus { get; init; }
        public required bool TextVerificationPassed { get; init; }
        public required bool AllSelectedTargetsVerified { get; init; }
        public required Guid[] VerificationRuleIds { get; init; }
        public required ReviewOccurrenceRecord[] Occurrences { get; init; }
        public required SanitizationExclusion[] SafeExclusions { get; init; }
        public required PreservedOccurrence[] AllowedFindings { get; init; }
        public required int ProhibitedTermFindingCount { get; init; }
        public required string ApprovalStatus { get; init; }
        public DateTimeOffset? DecisionUtc { get; init; }
    }

    private sealed record ReviewOccurrenceRecord
    {
        public required Guid RuleId { get; init; }
        public required int Start { get; init; }
        public required int SourceLength { get; init; }
        public required DocumentProcessor.Core.Sanitization.SanitizationAction Action { get; init; }
    }

    private static string[] ExtractTags(string content) => System.Text.RegularExpressions.Regex.Matches(
            content, @"\b[A-Z]{2,}[A-Z0-9]*[-_]?[A-Z0-9]+\b", System.Text.RegularExpressions.RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1))
        .Select(match => match.Value).Distinct(StringComparer.Ordinal).Take(500).ToArray();

    private static string RemoveCatalogRecord(string jsonl, string documentId)
    {
        var retained = new List<string>();
        foreach (var line in jsonl.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries))
        {
            using var json = JsonDocument.Parse(line);
            if (!string.Equals(json.RootElement.GetProperty("documentId").GetString(), documentId, StringComparison.OrdinalIgnoreCase)) retained.Add(line);
        }
        return retained.Count == 0 ? string.Empty : string.Join('\n', retained) + "\n";
    }

    private async Task RebuildPortableIndexesAsync(string projectRoot, CancellationToken cancellationToken)
    {
        var catalogPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.jsonl");
        var entries = new List<(string Id, string? Revision, string Path, HashSet<string> Tags)>();
        foreach (var line in await File.ReadAllLinesAsync(catalogPath, cancellationToken))
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var json = JsonDocument.Parse(line);
            var root = json.RootElement;
            var id = root.GetProperty("documentId").GetString()!;
            var revision = root.TryGetProperty("revision", out var revisionValue) && revisionValue.ValueKind == JsonValueKind.String ? revisionValue.GetString() : null;
            var path = root.GetProperty("markdownPath").GetString()!;
            var tags = root.TryGetProperty("tags", out var tagValues) ? tagValues.EnumerateArray().Select(value => value.GetString()!).ToHashSet(StringComparer.Ordinal) : [];
            entries.Add((id, revision, path, tags));
        }
        var relationships = new List<string>();
        for (var left = 0; left < entries.Count; left++)
            for (var right = left + 1; right < entries.Count; right++)
            {
                var shared = entries[left].Tags.Intersect(entries[right].Tags, StringComparer.Ordinal).Take(20).ToArray();
                if (shared.Length > 0) relationships.Add(JsonSerializer.Serialize(new { sourceDocumentId = entries[left].Id, relatedDocumentId = entries[right].Id, relation = "shared_tags", sharedTags = shared }));
            }
        await writer.WriteAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/relationships.jsonl"), relationships.Count == 0 ? string.Empty : string.Join('\n', relationships) + "\n", cancellationToken);
        var index = new StringBuilder("# Approved project documents\n\n");
        foreach (var entry in entries.OrderBy(entry => entry.Id, StringComparer.Ordinal))
            index.Append("- [").Append(entry.Id).Append("](").Append(entry.Path.Replace('\\', '/')).Append(')').Append(string.IsNullOrWhiteSpace(entry.Revision) ? string.Empty : $" — revision {entry.Revision}").AppendLine();
        await writer.WriteAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/project-index.md"), index.ToString(), cancellationToken);
    }
}
