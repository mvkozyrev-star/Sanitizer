using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Infrastructure.Processing;
using DocumentProcessor.Storage.Jobs;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.App.Tests;

public sealed class BackgroundQueueTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-processor-queue-{Guid.NewGuid():N}");

    public BackgroundQueueTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task Cancel_StopsRunningWorkAndPersistsCanceledState()
    {
        var projects = new ProjectFileSystem();
        var project = await projects.CreateAsync(_root, "Queue Test");
        var projectRoot = Path.Combine(_root, "Queue Test");
        var job = JobRecord.Create(project.ProjectId, "Cancelable", _root);
        var jobs = new JsonJobStore();
        await jobs.SaveAsync(projectRoot, job);
        var processor = new BlockingProcessor();
        var queue = new BoundedSubmissionQueue(processor, jobs);
        await queue.StartAsync(CancellationToken.None);
        try
        {
            var queued = await queue.EnqueueAsync(projectRoot, job);
            await processor.Started.Task.WaitAsync(TimeSpan.FromSeconds(5));

            Assert.True(queue.Cancel(job.JobId));
            await Assert.ThrowsAnyAsync<OperationCanceledException>(async () => await queued.Completion);
            var saved = await jobs.LoadAsync(projectRoot, job.JobId);
            Assert.Equal(JobStatus.Canceled, saved.Status);
        }
        finally
        {
            await queue.StopAsync(CancellationToken.None);
            queue.Dispose();
        }
    }

    [Fact]
    public async Task Quarantine_MovesIncompleteGeneratedFileAndLeavesOriginal()
    {
        var projects = new ProjectFileSystem();
        await projects.CreateAsync(_root, "Quarantine Test");
        var projectRoot = Path.Combine(_root, "Quarantine Test");
        var generatedRelative = "sanitized/documents/DOC-TEST.md";
        var generated = ProjectFileSystem.ResolveInsideRoot(projectRoot, generatedRelative);
        var original = ProjectFileSystem.ResolveInsideRoot(projectRoot, "originals/DOC-TEST/source.txt");
        Directory.CreateDirectory(Path.GetDirectoryName(generated)!);
        Directory.CreateDirectory(Path.GetDirectoryName(original)!);
        await File.WriteAllTextAsync(generated, "partial");
        await File.WriteAllTextAsync(original, "original");
        var jobId = Guid.NewGuid();

        new IncompleteArtifactQuarantine().Move(projectRoot, jobId, [new IncompleteArtifact(generated, generatedRelative)]);

        Assert.False(File.Exists(generated));
        Assert.True(File.Exists(original));
        Assert.Single(Directory.GetFiles(Path.Combine(projectRoot, "working", "quarantine", jobId.ToString("N"))));
    }

    public void Dispose()
    {
        if (Directory.Exists(_root))
        {
            Directory.Delete(_root, recursive: true);
        }
    }

    private sealed class BlockingProcessor : ISubmissionProcessingService
    {
        public TaskCompletionSource Started { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public async Task<SubmissionProcessingOutcome> ProcessAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default)
        {
            Started.TrySetResult();
            await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken);
            throw new InvalidOperationException("Unreachable");
        }
    }
}

