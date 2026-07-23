using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Core.Submissions;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Application.Submissions;
using DocumentProcessor.Infrastructure.Processing;
using DocumentProcessor.Infrastructure.Review;
using DocumentProcessor.Processing.Discovery;
using DocumentProcessor.Processing.Documents;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Storage;
using DocumentProcessor.Storage.Jobs;
using DocumentProcessor.Storage.Projects;
using System.IO.Compression;
using System.Text;

namespace DocumentProcessor.App.Tests;

public sealed class SubmissionWorkflowTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-processor-{Guid.NewGuid():N}");

    public SubmissionWorkflowTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task TextSubmission_PreservesOriginalSanitizesVerifiesAndQueuesReview()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "source")).FullName;
        var sourcePath = Path.Combine(sourceRoot, "narrative.txt");
        await File.WriteAllTextAsync(sourcePath, "ABC Manufacturing approved Project Apollo.");
        await File.WriteAllTextAsync(Path.Combine(sourceRoot, "duplicate.txt"), "ABC Manufacturing approved Project Apollo.");
        await File.WriteAllTextAsync(Path.Combine(sourceRoot, "drawing.dwg"), "ABC Manufacturing");

        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "projects"), "Central Utility");
        var projectRoot = Path.Combine(_root, "projects", "Central Utility");
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Initial issue" },
            [new SubmissionSource { Path = sourceRoot, Kind = SubmissionSourceKind.Folder }],
            [
                Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]"),
                Rule("Project Apollo", SanitizationAction.Delete),
            ]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var jobStore = new JsonJobStore();
        await jobStore.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(),
            new SourceFileService(),
            new TextDocumentAdapter(),
            new TextSanitizationEngine(),
            new TextProhibitedTermVerifier(),
            new AtomicFileWriter(),
            jobStore);

        var outcome = await processor.ProcessAsync(projectRoot, job);

        var document = Assert.Single(outcome.Documents, item => item.SanitizedRelativePath is not null);
        Assert.Equal(2, outcome.Documents.Count);
        Assert.Equal(1, outcome.DuplicateCount);
        Assert.Equal(1, outcome.UnsupportedCount);
        Assert.True(document.VerificationPassed);
        Assert.True(document.RequiresReview);
        var sanitized = await File.ReadAllTextAsync(ProjectFileSystem.ResolveInsideRoot(projectRoot, document.SanitizedRelativePath!));
        Assert.Equal("[CUSTOMER] approved .", sanitized);
        var originalPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, document.OriginalRelativePath);
        Assert.True(File.Exists(originalPath));
        Assert.True(File.GetAttributes(originalPath).HasFlag(FileAttributes.ReadOnly));
        Assert.Equal("ABC Manufacturing approved Project Apollo.", await File.ReadAllTextAsync(originalPath));
        var savedJob = await jobStore.LoadAsync(projectRoot, job.JobId);
        Assert.Equal(JobStatus.Completed, savedJob.Status);
        Assert.NotNull(savedJob.Submission);
        Assert.Equal(2, savedJob.Submission.Rules.Count);

        var reviews = new LocalTextReviewService(jobStore, new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter());
        var pending = Assert.Single(await reviews.GetPendingAsync(projectRoot), item => item.DocumentId == document.DocumentId);
        Assert.True(pending.CanApprove);
        var comparison = await reviews.LoadContentAsync(projectRoot, pending.ReviewId);
        Assert.Contains("ABC Manufacturing", comparison.OriginalContent, StringComparison.Ordinal);
        Assert.DoesNotContain("ABC Manufacturing", comparison.SanitizedContent, StringComparison.Ordinal);
        var deleteOccurrence = Assert.Single(await reviews.GetOccurrencesAsync(projectRoot, pending.ReviewId), occurrence => occurrence.Action == "Delete");
        await reviews.RestoreOccurrenceAsync(projectRoot, pending.ReviewId, deleteOccurrence.RuleId, deleteOccurrence.SourceStart, applyToMatchingOccurrences: false);
        comparison = await reviews.LoadContentAsync(projectRoot, pending.ReviewId);
        Assert.Contains("Project Apollo", comparison.SanitizedContent, StringComparison.Ordinal);
        await reviews.ApproveAsync(projectRoot, pending.ReviewId);
        Assert.Empty(await reviews.GetPendingAsync(projectRoot));
        var catalog = await File.ReadAllTextAsync(Path.Combine(projectRoot, "index", "catalog.jsonl"));
        Assert.Contains(document.DocumentId, catalog, StringComparison.Ordinal);
        Assert.DoesNotContain("ABC Manufacturing", catalog, StringComparison.Ordinal);
    }

    [Fact]
    public async Task ReplacementContainingProhibitedTerm_FailsIndependentVerification()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "source-verification")).FullName;
        await File.WriteAllTextAsync(Path.Combine(sourceRoot, "spec.md"), "ABC Manufacturing");
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "projects-verification"), "Verification Test");
        var projectRoot = Path.Combine(_root, "projects-verification", "Verification Test");
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Verification" },
            [new SubmissionSource { Path = sourceRoot, Kind = SubmissionSourceKind.Folder }],
            [
                Rule("ABC Manufacturing", SanitizationAction.Mask, "Project Apollo"),
                Rule("Project Apollo", SanitizationAction.Delete),
            ]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var jobStore = new JsonJobStore();
        await jobStore.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(), new SourceFileService(), new TextDocumentAdapter(),
            new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter(), jobStore);

        var outcome = await processor.ProcessAsync(projectRoot, job);

        Assert.False(Assert.Single(outcome.Documents).VerificationPassed);
        var report = await File.ReadAllTextAsync(Directory.GetFiles(Path.Combine(projectRoot, "review", "pending"), "*.json").Single());
        Assert.Contains("\"prohibitedTermFindingCount\": 1", report, StringComparison.Ordinal);
        Assert.DoesNotContain("ABC Manufacturing", report, StringComparison.Ordinal);
        Assert.DoesNotContain("Project Apollo", report, StringComparison.Ordinal);
        var reviews = new LocalTextReviewService(jobStore, new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter());
        var pending = Assert.Single(await reviews.GetPendingAsync(projectRoot));
        await Assert.ThrowsAsync<InvalidOperationException>(() => reviews.ApproveAsync(projectRoot, pending.ReviewId));
    }

    [Fact]
    public async Task ApproveAllVerified_ApprovesEligibleDocumentsAndLeavesBlockedDocumentsPending()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "batch-review-source")).FullName;
        await File.WriteAllTextAsync(Path.Combine(sourceRoot, "eligible.txt"), "ABC Manufacturing approved");
        await File.WriteAllTextAsync(Path.Combine(sourceRoot, "blocked.txt"), "Project Apollo blocked");
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "batch-review-projects"), "Batch Review");
        var projectRoot = Path.Combine(_root, "batch-review-projects", "Batch Review");
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Batch review" },
            [new SubmissionSource { Path = sourceRoot, Kind = SubmissionSourceKind.Folder }],
            [
                Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]"),
                Rule("Project Apollo", SanitizationAction.Mask, "ABC Manufacturing"),
            ]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var store = new JsonJobStore();
        await store.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(), new SourceFileService(), new TextDocumentAdapter(),
            new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter(), store);
        await processor.ProcessAsync(projectRoot, job);
        var reviews = new LocalTextReviewService(
            store, new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter());
        var pendingBefore = await reviews.GetPendingAsync(projectRoot);
        Assert.Equal(2, pendingBefore.Count);
        Assert.Single(pendingBefore, document => document.CanApprove);
        Assert.Single(pendingBefore, document => !document.CanApprove);

        var approved = await reviews.ApproveAllVerifiedAsync(projectRoot);

        Assert.Equal(1, approved);
        Assert.False(Assert.Single(await reviews.GetPendingAsync(projectRoot)).CanApprove);
        var catalog = await File.ReadAllLinesAsync(Path.Combine(projectRoot, "index", "catalog.jsonl"));
        Assert.Single(catalog, line => !string.IsNullOrWhiteSpace(line));
    }

    [Fact]
    public async Task DocxWithoutVisuals_PassesSelectedVisualTargetVacuously()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "docx-without-visuals")).FullName;
        var sourcePath = Path.Combine(sourceRoot, "narrative.docx");
        CreateOpenXmlPackage(
            sourcePath,
            ("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>ABC Manufacturing narrative</w:t></w:r></w:p></w:body></w:document>"));
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "docx-projects"), "DOCX Verification");
        var projectRoot = Path.Combine(_root, "docx-projects", "DOCX Verification");
        var rule = Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]") with
        {
            Targets = SanitizationTarget.DocumentContent | SanitizationTarget.DrawingsAndImages,
        };
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "No visual content" },
            [new SubmissionSource { Path = sourcePath, Kind = SubmissionSourceKind.File }],
            [rule]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var store = new JsonJobStore();
        await store.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(), new SourceFileService(), new TextDocumentAdapter(),
            new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter(), store);

        var outcome = await processor.ProcessAsync(projectRoot, job);

        Assert.True(Assert.Single(outcome.Documents).VerificationPassed);
        var reviews = new LocalTextReviewService(store, new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter());
        Assert.True(Assert.Single(await reviews.GetPendingAsync(projectRoot)).CanApprove);
    }

    [Fact]
    public async Task CurrentFileRule_AppliesOnlyToItsSelectedFile()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "scope-source")).FullName;
        var firstPath = Path.Combine(sourceRoot, "first.txt");
        var secondPath = Path.Combine(sourceRoot, "second.txt");
        await File.WriteAllTextAsync(firstPath, "Project Apollo first");
        await File.WriteAllTextAsync(secondPath, "Project Apollo second");
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "scope-projects"), "Scope Test");
        var projectRoot = Path.Combine(_root, "scope-projects", "Scope Test");
        var rule = Rule("Project Apollo", SanitizationAction.Mask, "[PROJECT]") with
        {
            Scope = SanitizationScope.CurrentFile,
            CurrentFilePath = firstPath,
        };
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Scope" },
            [new SubmissionSource { Path = sourceRoot, Kind = SubmissionSourceKind.Folder }],
            [rule]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var store = new JsonJobStore();
        await store.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(), new SourceFileService(), new TextDocumentAdapter(),
            new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter(), store);

        var outcome = await processor.ProcessAsync(projectRoot, job);

        var first = Assert.Single(outcome.Documents, document => document.OriginalRelativePath.EndsWith("first.txt", StringComparison.Ordinal));
        var second = Assert.Single(outcome.Documents, document => document.OriginalRelativePath.EndsWith("second.txt", StringComparison.Ordinal));
        Assert.Equal("[PROJECT] first", await File.ReadAllTextAsync(Path.Combine(projectRoot, first.SanitizedRelativePath!)));
        Assert.Equal("Project Apollo second", await File.ReadAllTextAsync(Path.Combine(projectRoot, second.SanitizedRelativePath!)));
    }

    [Fact]
    public async Task ProjectRule_PersistsAndIsIncludedInLaterSubmission()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "project-policy-source")).FullName;
        var sourcePath = Path.Combine(sourceRoot, "input.txt");
        await File.WriteAllTextAsync(sourcePath, "ABC Manufacturing");
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "project-policy-projects"), "Policy Test");
        var projectRoot = Path.Combine(_root, "project-policy-projects", "Policy Test");
        var queue = new CapturingQueue();
        var service = new SubmissionService(new JsonJobStore(), queue, new JsonProjectPolicyStore(new AtomicFileWriter()));
        var projectRule = Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]") with { Scope = SanitizationScope.Project };
        var first = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "First" },
            [new SubmissionSource { Path = sourcePath, Kind = SubmissionSourceKind.File }],
            [projectRule]);
        await service.QueueAndProcessAsync(project.ProjectId, projectRoot, first);
        var later = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Later" },
            [new SubmissionSource { Path = sourcePath, Kind = SubmissionSourceKind.File }],
            []);

        await service.QueueAndProcessAsync(project.ProjectId, projectRoot, later);

        Assert.Contains(queue.LastJob!.Submission!.Rules, rule => rule.RuleId == projectRule.RuleId);
        Assert.True(File.Exists(Path.Combine(projectRoot, "sanitization-policy.json")));
    }

    [Fact]
    public async Task ResumeProject_EnqueuesPendingAndInterruptedJobs()
    {
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "resume-projects"), "Resume Workflow");
        var projectRoot = Path.Combine(_root, "resume-projects", "Resume Workflow");
        var jobs = new JsonJobStore();
        var sourcePath = Path.Combine(_root, "resume.txt");
        await File.WriteAllTextAsync(sourcePath, "resume");
        SubmissionDefinition Definition(string name) => SubmissionDefinition.Create(
            new SubmissionMetadata { Name = name },
            [new SubmissionSource { Path = sourcePath, Kind = SubmissionSourceKind.File }],
            []);
        var pending = JobRecord.Create(project.ProjectId, Definition("Pending"));
        var running = JobRecord.Create(project.ProjectId, Definition("Running")) with { Status = JobStatus.Running };
        var completed = JobRecord.Create(project.ProjectId, Definition("Completed")) with { Status = JobStatus.Completed };
        await jobs.SaveAsync(projectRoot, pending);
        await jobs.SaveAsync(projectRoot, running);
        await jobs.SaveAsync(projectRoot, completed);
        var queue = new CapturingQueue();
        var service = new SubmissionService(jobs, queue, new JsonProjectPolicyStore(new AtomicFileWriter()));

        var count = await service.ResumeProjectAsync(projectRoot);

        Assert.Equal(2, count);
        Assert.Contains(queue.Jobs, job => job.JobId == pending.JobId);
        Assert.Contains(queue.Jobs, job => job.JobId == running.JobId);
        Assert.DoesNotContain(queue.Jobs, job => job.JobId == completed.JobId);
    }

    [Fact]
    public async Task ZipSubmission_PreservesArchiveAndProcessesTextLeaf()
    {
        var sourceRoot = Directory.CreateDirectory(Path.Combine(_root, "zip-source")).FullName;
        var zipPath = Path.Combine(sourceRoot, "documents.zip");
        using (var archive = ZipFile.Open(zipPath, ZipArchiveMode.Create))
        {
            var entry = archive.CreateEntry("nested/narrative.txt");
            await using var writer = new StreamWriter(entry.Open(), Encoding.UTF8);
            await writer.WriteAsync("ABC Manufacturing sequence");
        }

        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(Path.Combine(_root, "zip-projects"), "ZIP Workflow");
        var projectRoot = Path.Combine(_root, "zip-projects", "ZIP Workflow");
        var submission = SubmissionDefinition.Create(
            new SubmissionMetadata { Name = "Archive submission" },
            [new SubmissionSource { Path = zipPath, Kind = SubmissionSourceKind.File }],
            [Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]")]);
        var job = JobRecord.Create(project.ProjectId, submission);
        var store = new JsonJobStore();
        await store.SaveAsync(projectRoot, job);
        var processor = new LocalSubmissionProcessingService(
            new FileDiscoveryService(), new SourceFileService(), new TextDocumentAdapter(),
            new TextSanitizationEngine(), new TextProhibitedTermVerifier(), new AtomicFileWriter(), store);

        var outcome = await processor.ProcessAsync(projectRoot, job);

        var document = Assert.Single(outcome.Documents);
        Assert.Equal("[CUSTOMER] sequence", await File.ReadAllTextAsync(Path.Combine(projectRoot, document.SanitizedRelativePath!)));
        Assert.Single(Directory.GetFiles(Path.Combine(projectRoot, "originals"), "documents.zip", SearchOption.AllDirectories));
        var saved = await store.LoadAsync(projectRoot, job.JobId);
        Assert.Contains(saved.Documents, progress => progress.SourceRelativePath == "documents.zip" && progress.Stage == DocumentProgressStage.Completed);
        Assert.Contains(saved.Documents, progress => progress.SourceRelativePath.Contains("documents.zip!/", StringComparison.Ordinal) && progress.Stage == DocumentProgressStage.AwaitingReview);
    }

    private static SanitizationRule Rule(string find, SanitizationAction action, string? replacement = null) => new()
    {
        RuleId = Guid.NewGuid(),
        Find = find,
        Action = action,
        Replacement = replacement,
        Targets = SanitizationTarget.DocumentContent,
        Scope = SanitizationScope.Submission,
        WholeWord = true,
    };

    private static void CreateOpenXmlPackage(string path, params (string Name, string Content)[] entries)
    {
        using var archive = ZipFile.Open(path, ZipArchiveMode.Create);
        foreach (var entry in entries)
        {
            using var stream = archive.CreateEntry(entry.Name).Open();
            var bytes = Encoding.UTF8.GetBytes(entry.Content);
            stream.Write(bytes);
        }
    }

    public void Dispose()
    {
        if (!Directory.Exists(_root))
        {
            return;
        }

        foreach (var file in Directory.EnumerateFiles(_root, "*", SearchOption.AllDirectories))
        {
            File.SetAttributes(file, FileAttributes.Normal);
        }

        Directory.Delete(_root, recursive: true);
    }

    private sealed class CapturingQueue : ISubmissionQueue
    {
        public JobRecord? LastJob { get; private set; }
        public List<JobRecord> Jobs { get; } = [];

        public ValueTask<QueuedSubmission> EnqueueAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default)
        {
            LastJob = job;
            Jobs.Add(job);
            return ValueTask.FromResult(new QueuedSubmission(
                job.JobId,
                Task.FromResult(new SubmissionProcessingOutcome(job.JobId, [], 0, 0))));
        }

        public bool Cancel(Guid jobId) => false;
    }
}
