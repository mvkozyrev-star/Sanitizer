using System.Text.Json;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Storage.Jobs;

public sealed class JsonJobStore : IJobRepository
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private readonly AtomicFileWriter _writer;

    public JsonJobStore(AtomicFileWriter? writer = null) => _writer = writer ?? new AtomicFileWriter();

    public async Task SaveAsync(string projectRoot, JobRecord job, CancellationToken cancellationToken = default)
    {
        var path = GetPath(projectRoot, job.JobId);
        await _writer.WriteAllTextAsync(path, JsonSerializer.Serialize(job, JsonOptions), cancellationToken);
    }

    public async Task<JobRecord> LoadAsync(string projectRoot, Guid jobId, CancellationToken cancellationToken = default)
    {
        await using var stream = File.OpenRead(GetPath(projectRoot, jobId));
        return await JsonSerializer.DeserializeAsync<JobRecord>(stream, JsonOptions, cancellationToken)
            ?? throw new InvalidDataException("The saved job is invalid.");
    }

    public async Task<IReadOnlyList<JobRecord>> LoadResumableAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var jobs = await LoadAllAsync(projectRoot, cancellationToken);
        return jobs.Where(job => job.Status is JobStatus.Pending or JobStatus.Running)
            .OrderBy(job => job.CreatedUtc)
            .ToArray();
    }

    public async Task<IReadOnlyList<JobRecord>> LoadAllAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var jobsDirectory = ProjectFileSystem.ResolveInsideRoot(projectRoot, "working/jobs");
        if (!Directory.Exists(jobsDirectory))
        {
            return [];
        }

        var jobs = new List<JobRecord>();
        foreach (var path in Directory.EnumerateFiles(jobsDirectory, "*.json", SearchOption.TopDirectoryOnly))
        {
            cancellationToken.ThrowIfCancellationRequested();
            await using var stream = File.OpenRead(path);
            var job = await JsonSerializer.DeserializeAsync<JobRecord>(stream, JsonOptions, cancellationToken);
            if (job is not null)
            {
                jobs.Add(job);
            }
        }

        return jobs.OrderByDescending(job => job.CreatedUtc).ToArray();
    }

    private static string GetPath(string projectRoot, Guid jobId) =>
        ProjectFileSystem.ResolveInsideRoot(projectRoot, $"working/jobs/{jobId:N}.json");
}
