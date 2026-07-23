using System.Text.Json;
using System.Security.Cryptography;
using System.Text;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Discovery;
using DocumentProcessor.Processing.Documents;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Processing.Security;
using DocumentProcessor.Storage;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Infrastructure.Processing;

public sealed class LocalSubmissionProcessingService(
    FileDiscoveryService discovery,
    SourceFileService sourceFiles,
    TextDocumentAdapter textAdapter,
    TextSanitizationEngine sanitizer,
    TextProhibitedTermVerifier verifier,
    AtomicFileWriter writer,
    IJobRepository jobs,
    IncompleteArtifactQuarantine? quarantine = null,
    SecureZipExtractor? zipExtractor = null,
    DocumentFormatDetector? formatDetector = null,
    DocumentAdapterRegistry? adapterRegistry = null,
    IVisualSanitizationService? visualSanitizer = null) : ISubmissionProcessingService
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    public async Task<SubmissionProcessingOutcome> ProcessAsync(
        string projectRoot,
        JobRecord job,
        CancellationToken cancellationToken = default)
    {
        if (job.Submission is null)
        {
            throw new InvalidOperationException("The queued job does not contain a durable submission definition.");
        }

        var workingJob = UpdateAll(job, JobStatus.Running, null);
        await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
        var outcomes = new List<SubmissionDocumentOutcome>();
        var unsupportedCount = 0;
        var duplicateCount = 0;
        var seenHashes = new HashSet<string>(StringComparer.Ordinal);
        var incompleteArtifacts = new List<IncompleteArtifact>();
        quarantine ??= new IncompleteArtifactQuarantine();
        zipExtractor ??= new SecureZipExtractor();
        formatDetector ??= new DocumentFormatDetector();
        adapterRegistry ??= new DocumentAdapterRegistry([textAdapter, new OpenXmlDocumentAdapter(), new PdfDocumentAdapter()]);
        visualSanitizer ??= new UnavailableVisualSanitizationService();
        string? currentProgressId = null;
        try
        {
            var discovered = new List<DiscoveredFile>();
            foreach (var source in job.Submission.Sources)
            {
                var summary = await discovery.DiscoverAsync(source.Path, source.IncludeSubfolders, cancellationToken);
                discovered.AddRange(summary.Files.Where(file => !file.IsTemporary));
            }

            foreach (var file in discovered)
            {
                workingJob = EnsureProgress(workingJob, file.RelativePath);
            }

            workingJob = CompleteStep(workingJob, ProcessingStepKind.DiscoverFiles);
            workingJob = CompleteStep(workingJob, ProcessingStepKind.ValidateSource);
            await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);

            var processableFiles = new List<DiscoveredFile>();
            foreach (var file in discovered)
            {
                var discoveredFormat = await formatDetector.DetectAsync(file.FullPath, cancellationToken);
                if (discoveredFormat != DocumentFormat.Zip)
                {
                    processableFiles.Add(file);
                    continue;
                }

                currentProgressId = GetProgressId(file.RelativePath);
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Validating, 10, "Checking archive safety");
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var archiveHash = await sourceFiles.CalculateSha256Async(file.FullPath, cancellationToken);
                var archiveId = $"ARCHIVE-{archiveHash[7..19].ToUpperInvariant()}";
                var archiveOriginalPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, $"originals/{archiveId}/{Path.GetFileName(file.FullPath)}");
                if (!File.Exists(archiveOriginalPath))
                {
                    await sourceFiles.CopyOriginalAsync(file.FullPath, archiveOriginalPath, cancellationToken);
                }

                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Reading, 35, "Safely extracting archive");
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var archiveWorkingRoot = ProjectFileSystem.ResolveInsideRoot(projectRoot, $"working/archive/{job.JobId:N}/{archiveId}");
                IReadOnlyList<string> extractedFiles;
                if (Directory.Exists(archiveWorkingRoot))
                {
                    extractedFiles = Directory.EnumerateFiles(archiveWorkingRoot, "*", SearchOption.AllDirectories).ToArray();
                }
                else
                {
                    extractedFiles = (await zipExtractor.ExtractAsync(archiveOriginalPath, archiveWorkingRoot, cancellationToken: cancellationToken)).ExtractedFiles;
                }

                foreach (var extractedPath in extractedFiles)
                {
                    var relativeInsideArchive = Path.GetRelativePath(archiveWorkingRoot, extractedPath);
                    var sourceRelativePath = $"{file.RelativePath}!/{relativeInsideArchive.Replace('\\', '/')}";
                    var info = new FileInfo(extractedPath);
                    var extracted = new DiscoveredFile(info.FullName, sourceRelativePath, info.Length, info.Extension, IsTemporary: false);
                    processableFiles.Add(extracted);
                    workingJob = EnsureProgress(workingJob, sourceRelativePath);
                }

                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Completed, 100, $"Archive opened safely: {extractedFiles.Count} file(s)");
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
            }

            foreach (var file in processableFiles)
            {
                cancellationToken.ThrowIfCancellationRequested();
                incompleteArtifacts.Clear();
                currentProgressId = GetProgressId(file.RelativePath);
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Validating, 5, "Checking document");
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var format = await formatDetector.DetectAsync(file.FullPath, cancellationToken);
                var adapter = adapterRegistry.Find(format);
                var isVisualFormat = IsVisualFormat(format);
                if (adapter is null && !(isVisualFormat && visualSanitizer.IsAvailable))
                {
                    unsupportedCount++;
                    outcomes.Add(new SubmissionDocumentOutcome(
                        $"UNSUPPORTED-{Guid.NewGuid():N}",
                        file.RelativePath,
                        null,
                        false,
                        true,
                        "This format is not yet supported for sanitization and cannot be approved for AI use."));
                    workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Unsupported, 100, "Unsupported for sanitization");
                    await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                    continue;
                }

                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.CopyingOriginal, 15, "Preserving original");
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var hash = await sourceFiles.CalculateSha256Async(file.FullPath, cancellationToken);
                if (!seenHashes.Add(hash))
                {
                    duplicateCount++;
                    workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Completed, 100, "Duplicate content skipped");
                    await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                    continue;
                }

                var documentId = $"DOC-{hash[7..19].ToUpperInvariant()}";
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Reading, 35, "Reading document", documentId);
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var reviewId = $"{documentId}-{job.JobId:N}"[..25];
                var originalRelativePath = $"originals/{documentId}/{Path.GetFileName(file.FullPath)}";
                var originalPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, originalRelativePath);
                if (!File.Exists(originalPath))
                {
                    await sourceFiles.CopyOriginalAsync(file.FullPath, originalPath, cancellationToken);
                }

                var applicableRules = job.Submission.Rules.Where(rule =>
                    rule.Scope != SanitizationScope.CurrentFile ||
                    string.Equals(Path.GetFullPath(rule.CurrentFilePath!), Path.GetFullPath(file.FullPath), StringComparison.OrdinalIgnoreCase)).ToArray();
                var extracted = adapter is null
                    ? new ExtractedDocument(string.Empty, new Dictionary<string, string>(), RequiresOcr: true)
                    : await adapter.ExtractAsync(originalPath, cancellationToken);
                var visualPages = new List<SanitizedVisualPage>();
                if (isVisualFormat && visualSanitizer.IsAvailable)
                {
                    workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Reading, 45, "Reading visible page content", documentId);
                    await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                    visualPages.AddRange(await visualSanitizer.SanitizeAsync(originalPath, format, applicableRules, cancellationToken));
                }
                if (extracted.ExtractedImages.Count > 0 && visualSanitizer.IsAvailable)
                {
                    var nextPage = visualPages.Count + 1;
                    for (var imageIndex = 0; imageIndex < extracted.ExtractedImages.Count; imageIndex++)
                    {
                        var image = extracted.ExtractedImages[imageIndex];
                        var extension = ExtensionForMediaType(image.MediaType);
                        var relative = $"working/extracted-images/{reviewId}/image-{imageIndex + 1:0000}{extension}";
                        var imagePath = ProjectFileSystem.ResolveInsideRoot(projectRoot, relative);
                        await WriteBytesAtomicallyAsync(imagePath, image.Content, cancellationToken);
                        incompleteArtifacts.Add(new IncompleteArtifact(imagePath, relative));
                        var imageFormat = await formatDetector.DetectAsync(imagePath, cancellationToken);
                        var processedImages = await visualSanitizer.SanitizeAsync(imagePath, imageFormat, applicableRules, cancellationToken);
                        visualPages.AddRange(processedImages.Select(page => page with { PageNumber = nextPage++ }));
                    }
                }
                var canonicalText = format is DocumentFormat.PlainText or DocumentFormat.Csv
                    ? extracted.Markdown
                    : AppendMetadata(extracted.Markdown, extracted.Metadata);
                canonicalText = AppendVisualText(canonicalText, visualPages);
                var extractedRelativePath = $"working/extracted-text/{reviewId}.md";
                var extractedPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, extractedRelativePath);
                await writer.WriteAllTextAsync(
                    extractedPath,
                    canonicalText,
                    cancellationToken);
                incompleteArtifacts.Add(new IncompleteArtifact(extractedPath, extractedRelativePath));

                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Sanitizing, 60, "Applying sanitization rules", documentId);
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var textTargets = SanitizationTarget.DocumentContent | SanitizationTarget.Metadata;
                var result = sanitizer.Sanitize(canonicalText, applicableRules, textTargets);
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Verifying, 80, "Checking sanitized document", documentId);
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
                var verification = verifier.Verify(result.Content, applicableRules, textTargets);
                var allTargetsSupported = applicableRules
                    .Where(rule => rule.IsEnabled)
                    .All(rule => (rule.Targets & SanitizationTarget.DrawingsAndImages) == 0 ||
                        (extracted.UnsupportedVisualCount == 0 &&
                            ((!isVisualFormat && extracted.ExtractedImages.Count == 0) ||
                                (visualPages.Count > 0 && visualPages.All(page => page.VerificationPassed)))));
                var sanitizedRelativePath = $"sanitized/documents/{reviewId}.md";
                var sanitizedPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, sanitizedRelativePath);
                await writer.WriteAllTextAsync(
                    sanitizedPath,
                    result.Content,
                    cancellationToken);
                incompleteArtifacts.Add(new IncompleteArtifact(sanitizedPath, sanitizedRelativePath));
                var sanitizedVisualRelativePaths = new List<string>();
                var originalVisualRelativePaths = new List<string>();
                foreach (var page in visualPages)
                {
                    var originalVisualRelative = $"working/rendered-pages/{reviewId}/page-{page.PageNumber:0000}.png";
                    var originalVisualPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, originalVisualRelative);
                    await WriteBytesAtomicallyAsync(originalVisualPath, page.OriginalPng, cancellationToken);
                    originalVisualRelativePaths.Add(originalVisualRelative);
                    incompleteArtifacts.Add(new IncompleteArtifact(originalVisualPath, originalVisualRelative));
                    var relative = $"sanitized/drawings/{reviewId}/page-{page.PageNumber:0000}.png";
                    var path = ProjectFileSystem.ResolveInsideRoot(projectRoot, relative);
                    await WriteBytesAtomicallyAsync(path, page.SanitizedPng, cancellationToken);
                    sanitizedVisualRelativePaths.Add(relative);
                    incompleteArtifacts.Add(new IncompleteArtifact(path, relative));
                }

                var report = new
                {
                    jobId = job.JobId,
                    reviewId,
                    documentId,
                    sourceHash = hash,
                    originalRelativePath,
                    sourceSubmissionPath = file.RelativePath,
                    detectedFormat = format.ToString(),
                    pageOrSheetCount = extracted.PageOrSheetCount,
                    revision = job.Submission.Metadata.Revision,
                    discipline = job.Submission.Metadata.Discipline,
                    documentStatus = job.Submission.Metadata.DocumentStatus,
                    extractedRelativePath,
                    sanitizedRelativePath,
                    sanitizedVisualRelativePaths,
                    originalVisualRelativePaths,
                    visualVerificationPassed = visualPages.Select(page => page.VerificationPassed).ToArray(),
                    replacementCount = result.Occurrences.Count,
                    appliedRuleIds = result.Occurrences.Select(occurrence => occurrence.RuleId).Distinct().ToArray(),
                    occurrences = result.Occurrences.Select(occurrence => new
                    {
                        occurrence.RuleId,
                        occurrence.Start,
                        occurrence.SourceLength,
                        occurrence.Action,
                    }).ToArray(),
                    safeExclusions = Array.Empty<SanitizationExclusion>(),
                    allowedFindings = Array.Empty<PreservedOccurrence>(),
                    verificationRuleIds = applicableRules.Where(rule => rule.IsEnabled).Select(rule => rule.RuleId).ToArray(),
                    prohibitedTermFindingCount = verification.Findings.Count,
                    textVerificationPassed = verification.Passed,
                    allSelectedTargetsVerified = allTargetsSupported,
                    approvalStatus = "pending",
                };
                var reportRelativePath = $"review/pending/{reviewId}.json";
                var reportPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, reportRelativePath);
                await writer.WriteAllTextAsync(
                    reportPath,
                    JsonSerializer.Serialize(report, JsonOptions),
                    cancellationToken);
                incompleteArtifacts.Clear();

                outcomes.Add(new SubmissionDocumentOutcome(
                    documentId,
                    originalRelativePath,
                    sanitizedRelativePath,
                    verification.Passed,
                    true,
                    allTargetsSupported
                        ? "Text sanitization finished. Review and approval are still required."
                        : "Text was processed, but one or more selected targets require a later visual or metadata processor."));
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.AwaitingReview, 100, "Waiting for review", documentId);
                await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
            }

            foreach (var step in new[]
                     {
                         ProcessingStepKind.CalculateHash,
                         ProcessingStepKind.CopyOriginals,
                         ProcessingStepKind.IdentifyFormat,
                         ProcessingStepKind.ExtractContent,
                         ProcessingStepKind.Sanitize,
                         ProcessingStepKind.GenerateOutputs,
                         ProcessingStepKind.Verify,
                         ProcessingStepKind.QueueForReview,
                     })
            {
                workingJob = CompleteStep(workingJob, step);
            }

            workingJob = SkipRemaining(workingJob) with { Status = JobStatus.Completed, UpdatedUtc = DateTimeOffset.UtcNow };
            await jobs.SaveAsync(projectRoot, workingJob, cancellationToken);
            return new SubmissionProcessingOutcome(job.JobId, outcomes, unsupportedCount, duplicateCount);
        }
        catch (OperationCanceledException)
        {
            quarantine.Move(projectRoot, job.JobId, incompleteArtifacts);
            if (currentProgressId is not null)
            {
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Canceled, 0, "Canceled safely");
            }
            workingJob = workingJob with { Status = JobStatus.Canceled, UpdatedUtc = DateTimeOffset.UtcNow };
            await jobs.SaveAsync(projectRoot, workingJob, CancellationToken.None);
            throw;
        }
        catch (Exception exception)
        {
            var friendlyMessage = FriendlyFailure(exception);
            if (currentProgressId is not null)
            {
                workingJob = UpdateProgress(workingJob, currentProgressId, DocumentProgressStage.Failed, 0, friendlyMessage);
            }
            workingJob = workingJob with
            {
                Status = JobStatus.Failed,
                FailureCode = exception.GetType().Name,
                FailureMessage = friendlyMessage,
                UpdatedUtc = DateTimeOffset.UtcNow,
                Steps = workingJob.Steps.Select(step => step.Status == JobStatus.Pending
                    ? step with { Status = JobStatus.Failed, ErrorCode = exception.GetType().Name, CompletedUtc = DateTimeOffset.UtcNow }
                    : step).ToArray(),
            };
            await jobs.SaveAsync(projectRoot, workingJob, CancellationToken.None);
            throw;
        }
    }

    private static string AppendMetadata(string markdown, IReadOnlyDictionary<string, string> metadata)
    {
        if (metadata.Count == 0)
        {
            return markdown;
        }

        var builder = new StringBuilder(markdown.TrimEnd());
        builder.AppendLine().AppendLine().AppendLine("## Document properties").AppendLine();
        foreach (var item in metadata.OrderBy(item => item.Key, StringComparer.OrdinalIgnoreCase))
        {
            builder.Append("- ").Append(item.Key).Append(": ").AppendLine(item.Value.Replace("\r", " ").Replace("\n", " "));
        }
        return builder.ToString();
    }

    private static string AppendVisualText(string markdown, IReadOnlyList<SanitizedVisualPage> pages)
    {
        if (pages.Count == 0) return markdown;
        var builder = new StringBuilder(markdown.TrimEnd());
        foreach (var page in pages)
        {
            builder.AppendLine().AppendLine().AppendLine($"## Visible content, page {page.PageNumber}").AppendLine();
            builder.AppendLine(page.OriginalOcrText);
        }
        return builder.ToString();
    }

    private static bool IsVisualFormat(DocumentFormat format) => format is DocumentFormat.Pdf or DocumentFormat.Png or DocumentFormat.Jpeg or DocumentFormat.Tiff or DocumentFormat.Bmp or DocumentFormat.Webp;

    private static string ExtensionForMediaType(string mediaType) => mediaType switch
    {
        "image/png" => ".png",
        "image/jpeg" => ".jpg",
        "image/tiff" => ".tiff",
        "image/bmp" => ".bmp",
        "image/webp" => ".webp",
        _ => ".bin",
    };

    private static async Task WriteBytesAtomicallyAsync(string path, byte[] content, CancellationToken cancellationToken)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = $"{path}.{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllBytesAsync(temporary, content, cancellationToken);
            File.Move(temporary, path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    private static string FriendlyFailure(Exception exception) => exception switch
    {
        UnauthorizedAccessException => "Access was denied. The original is safe; choose an accessible location or check Windows folder protection, then retry.",
        InvalidDataException => "The document is damaged, encrypted, or failed a safety check. The original is safe; replace it or leave it out.",
        NotSupportedException => "A required local document feature is unavailable. The original is safe; install the needed Windows language support or leave it out.",
        IOException => "The file could not be read or written. The original is safe; close other programs using it and retry.",
        _ => "Processing stopped safely. The original is unchanged; retry the submission or leave this document out.",
    };

    private static JobRecord EnsureProgress(JobRecord job, string sourceRelativePath)
    {
        var progressId = GetProgressId(sourceRelativePath);
        if (job.Documents.Any(document => document.ProgressId == progressId))
        {
            return job;
        }

        return job with
        {
            Documents = [.. job.Documents, new DocumentJobProgress
            {
                ProgressId = progressId,
                SourceRelativePath = sourceRelativePath,
                Stage = DocumentProgressStage.Waiting,
                PercentComplete = 0,
                StatusMessage = "Waiting",
                UpdatedUtc = DateTimeOffset.UtcNow,
            }],
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
    }

    private static JobRecord UpdateProgress(
        JobRecord job,
        string progressId,
        DocumentProgressStage stage,
        int percent,
        string message,
        string? documentId = null)
    {
        var now = DateTimeOffset.UtcNow;
        return job with
        {
            UpdatedUtc = now,
            Documents = job.Documents.Select(document => document.ProgressId == progressId
                ? document with
                {
                    Stage = stage,
                    PercentComplete = Math.Clamp(percent, 0, 100),
                    StatusMessage = message,
                    DocumentId = documentId ?? document.DocumentId,
                    UpdatedUtc = now,
                }
                : document).ToArray(),
        };
    }

    private static string GetProgressId(string sourceRelativePath)
    {
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(sourceRelativePath.Replace('\\', '/').ToUpperInvariant()));
        return $"FILE-{Convert.ToHexString(hash.AsSpan(0, 8))}";
    }

    private static JobRecord CompleteStep(JobRecord job, ProcessingStepKind kind)
    {
        var now = DateTimeOffset.UtcNow;
        return job with
        {
            UpdatedUtc = now,
            Steps = job.Steps.Select(step => step.Kind == kind
                ? step with { Status = JobStatus.Completed, StartedUtc = step.StartedUtc ?? now, CompletedUtc = now, Attempt = step.Attempt + 1 }
                : step).ToArray(),
        };
    }

    private static JobRecord SkipRemaining(JobRecord job) => job with
    {
        Steps = job.Steps.Select(step => step.Status == JobStatus.Pending ? step with { Status = JobStatus.Skipped } : step).ToArray(),
    };

    private static JobRecord UpdateAll(JobRecord job, JobStatus status, string? errorCode) => job with
    {
        Status = status,
        UpdatedUtc = DateTimeOffset.UtcNow,
        Steps = job.Steps.Select(step => step with { ErrorCode = errorCode }).ToArray(),
    };
}
