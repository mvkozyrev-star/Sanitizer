using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Core.Submissions;

namespace DocumentProcessor.Application.Submissions;

public sealed class SubmissionService(
    IJobRepository jobs,
    ISubmissionQueue queue,
    IProjectPolicyRepository projectPolicies)
{
    public Task<IReadOnlyList<JobRecord>> FindWorkToResumeAsync(string projectRoot, CancellationToken cancellationToken = default) =>
        jobs.LoadResumableAsync(projectRoot, cancellationToken);

    public async Task<SubmissionProcessingOutcome> QueueAndProcessAsync(
        Guid projectId,
        string projectRoot,
        SubmissionDefinition submission,
        CancellationToken cancellationToken = default)
    {
        var queued = await QueueSubmissionAsync(projectId, projectRoot, submission, cancellationToken);
        return await queued.Completion.WaitAsync(cancellationToken);
    }

    public async Task<QueuedSubmission> QueueSubmissionAsync(
        Guid projectId,
        string projectRoot,
        SubmissionDefinition submission,
        CancellationToken cancellationToken = default)
    {
        var persistedProjectRules = (await projectPolicies.LoadAsync(projectRoot, cancellationToken)).ToDictionary(rule => rule.RuleId);
        foreach (var rule in submission.Rules.Where(rule => rule.Scope == Core.Sanitization.SanitizationScope.Project))
        {
            persistedProjectRules[rule.RuleId] = rule;
        }

        await projectPolicies.SaveAsync(projectRoot, [.. persistedProjectRules.Values], cancellationToken);
        var effectiveRules = submission.Rules.Where(rule => rule.Scope != Core.Sanitization.SanitizationScope.Project)
            .Concat(persistedProjectRules.Values)
            .ToArray();
        var effectiveSubmission = submission with { Rules = effectiveRules };
        var job = JobRecord.Create(projectId, effectiveSubmission);
        await jobs.SaveAsync(projectRoot, job, cancellationToken);
        return await queue.EnqueueAsync(projectRoot, job, cancellationToken);
    }

    public async Task<int> ResumeProjectAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var resumable = await jobs.LoadResumableAsync(projectRoot, cancellationToken);
        var resumedCount = 0;
        foreach (var job in resumable)
        {
            if (job.Submission is null)
            {
                await jobs.SaveAsync(projectRoot, job with
                {
                    Status = JobStatus.Failed,
                    UpdatedUtc = DateTimeOffset.UtcNow,
                }, cancellationToken);
                continue;
            }

            await queue.EnqueueAsync(projectRoot, job, cancellationToken);
            resumedCount++;
        }

        return resumedCount;
    }

    public bool Cancel(Guid jobId) => queue.Cancel(jobId);

    public Task<IReadOnlyList<JobRecord>> GetProjectJobsAsync(string projectRoot, CancellationToken cancellationToken = default) =>
        jobs.LoadAllAsync(projectRoot, cancellationToken);

    public async Task<QueuedSubmission> RetryAsync(
        string projectRoot,
        Guid jobId,
        CancellationToken cancellationToken = default)
    {
        var previous = await jobs.LoadAsync(projectRoot, jobId, cancellationToken);
        if (previous.Status is not (JobStatus.Failed or JobStatus.Canceled))
        {
            throw new InvalidOperationException("Only failed or canceled submissions can be retried.");
        }

        if (previous.Submission is null)
        {
            throw new InvalidOperationException("This older submission does not contain enough saved information to retry.");
        }

        var retry = JobRecord.Create(previous.ProjectId, previous.Submission) with
        {
            SubmissionName = $"{previous.SubmissionName} (retry)",
        };
        await jobs.SaveAsync(projectRoot, retry, cancellationToken);
        return await queue.EnqueueAsync(projectRoot, retry, cancellationToken);
    }
}
