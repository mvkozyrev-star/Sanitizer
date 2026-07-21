using System.Collections.Concurrent;
using System.Threading.Channels;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Jobs;
using Microsoft.Extensions.Hosting;

namespace DocumentProcessor.Infrastructure.Processing;

public sealed class BoundedSubmissionQueue(
    ISubmissionProcessingService processor,
    IJobRepository jobs) : BackgroundService, ISubmissionQueue
{
    private readonly Channel<WorkItem> _channel = Channel.CreateBounded<WorkItem>(new BoundedChannelOptions(32)
    {
        FullMode = BoundedChannelFullMode.Wait,
        SingleReader = false,
        SingleWriter = false,
    });
    private readonly ConcurrentDictionary<Guid, WorkItem> _active = new();
    private readonly int _concurrency = Math.Clamp(Environment.ProcessorCount / 2, 1, 4);

    public async ValueTask<QueuedSubmission> EnqueueAsync(
        string projectRoot,
        JobRecord job,
        CancellationToken cancellationToken = default)
    {
        if (_active.TryGetValue(job.JobId, out var existing))
        {
            return new QueuedSubmission(job.JobId, existing.Completion.Task);
        }

        var item = new WorkItem(Path.GetFullPath(projectRoot), job);
        if (!_active.TryAdd(job.JobId, item))
        {
            var active = _active[job.JobId];
            return new QueuedSubmission(job.JobId, active.Completion.Task);
        }

        try
        {
            await _channel.Writer.WriteAsync(item, cancellationToken);
            return new QueuedSubmission(job.JobId, item.Completion.Task);
        }
        catch
        {
            _active.TryRemove(job.JobId, out _);
            item.Cancellation.Dispose();
            throw;
        }
    }

    public bool Cancel(Guid jobId)
    {
        if (!_active.TryGetValue(jobId, out var item))
        {
            return false;
        }

        item.Cancellation.Cancel();
        return true;
    }

    protected override Task ExecuteAsync(CancellationToken stoppingToken) =>
        Task.WhenAll(Enumerable.Range(0, _concurrency).Select(_ => ConsumeAsync(stoppingToken)));

    private async Task ConsumeAsync(CancellationToken stoppingToken)
    {
        await foreach (var item in _channel.Reader.ReadAllAsync(stoppingToken))
        {
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken, item.Cancellation.Token);
            try
            {
                linked.Token.ThrowIfCancellationRequested();
                var outcome = await processor.ProcessAsync(item.ProjectRoot, item.Job, linked.Token);
                item.Completion.TrySetResult(outcome);
            }
            catch (OperationCanceledException) when (linked.IsCancellationRequested)
            {
                var saved = await jobs.LoadAsync(item.ProjectRoot, item.Job.JobId, CancellationToken.None);
                if (saved.Status is JobStatus.Pending or JobStatus.Running)
                {
                    await jobs.SaveAsync(item.ProjectRoot, saved with
                    {
                        Status = JobStatus.Canceled,
                        UpdatedUtc = DateTimeOffset.UtcNow,
                    }, CancellationToken.None);
                }

                item.Completion.TrySetCanceled(item.Cancellation.Token.IsCancellationRequested
                    ? item.Cancellation.Token
                    : stoppingToken);
            }
            catch (Exception exception)
            {
                item.Completion.TrySetException(exception);
            }
            finally
            {
                _active.TryRemove(item.Job.JobId, out _);
                item.Cancellation.Dispose();
            }
        }
    }

    public override async Task StopAsync(CancellationToken cancellationToken)
    {
        _channel.Writer.TryComplete();
        foreach (var item in _active.Values)
        {
            item.Cancellation.Cancel();
        }

        await base.StopAsync(cancellationToken);
    }

    private sealed record WorkItem(string ProjectRoot, JobRecord Job)
    {
        public CancellationTokenSource Cancellation { get; } = new();
        public TaskCompletionSource<SubmissionProcessingOutcome> Completion { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);
    }
}

