using CommunityToolkit.Mvvm.ComponentModel;
using DocumentProcessor.Application.Projects;
using DocumentProcessor.Application.Submissions;
using DocumentProcessor.Core.Projects;
using DocumentProcessor.Core.Submissions;
using DocumentProcessor.Core.Jobs;
using System.Collections.ObjectModel;
using DocumentProcessor.Export;
using DocumentProcessor.Storage.Catalog;

namespace DocumentProcessor.App;

public sealed partial class MainWindowViewModel(
    ProjectService projectService,
    SubmissionService submissions,
    IAiWorkspaceExportService exporter,
    CatalogDatabase catalog,
    RecentProjectStore recentProjects) : ObservableObject
{
    private Guid? _projectId;
    private Guid? _activeJobId;
    [ObservableProperty]
    public partial string ProjectName { get; set; } = "No project selected";

    [ObservableProperty]
    public partial string ProjectLocation { get; set; } = "Create or open a project to begin.";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanReviewDocuments))]
    [NotifyPropertyChangedFor(nameof(CanPrepareWorkspace))]
    [NotifyPropertyChangedFor(nameof(CanSearch))]
    public partial bool HasProject { get; set; }

    [ObservableProperty]
    public partial int TotalDocuments { get; set; }

    [ObservableProperty]
    public partial int ProcessingDocuments { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanReviewDocuments))]
    public partial int ReviewRequiredDocuments { get; set; }

    [ObservableProperty]
    public partial int UnsupportedDocuments { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanPrepareWorkspace))]
    public partial int ApprovedDocuments { get; set; }

    [ObservableProperty]
    public partial string CurrentWorkMessage { get; set; } = "No background work is running.";

    [ObservableProperty]
    public partial bool CanCancelCurrentWork { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasSelectedJob))]
    [NotifyPropertyChangedFor(nameof(CanRetrySelectedJob))]
    public partial ProjectJobItemViewModel? SelectedJob { get; set; }

    public bool HasSelectedJob => SelectedJob is not null;
    public bool CanRetrySelectedJob => SelectedJob?.CanRetry == true;
    public bool CanReviewDocuments => HasProject && ReviewRequiredDocuments > 0;
    public bool CanPrepareWorkspace => HasProject && ApprovedDocuments > 0;
    public bool CanSearch => HasProject && !string.IsNullOrWhiteSpace(SearchText);

    public ObservableCollection<ProjectJobItemViewModel> ProjectJobs { get; } = [];
    public ObservableCollection<CatalogSearchItemViewModel> SearchResults { get; } = [];
    public ObservableCollection<RecentProjectItemViewModel> RecentProjects { get; } = [];

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasSelectedRecentProject))]
    public partial RecentProjectItemViewModel? SelectedRecentProject { get; set; }

    public bool HasSelectedRecentProject => SelectedRecentProject is not null;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanSearch))]
    public partial string SearchText { get; set; } = string.Empty;

    public async Task InitializeAsync()
    {
        RecentProjects.Clear();
        foreach (var recent in (await recentProjects.LoadAsync()).OrderByDescending(project => project.LastOpenedUtc))
            RecentProjects.Add(new RecentProjectItemViewModel(recent));
    }

    public async Task CreateProjectAsync(string parentDirectory, string name)
    {
        var project = await projectService.CreateAsync(parentDirectory, name);
        SetSelectedProject(project, Path.Combine(parentDirectory, project.DisplayName));
        await RememberCurrentProjectAsync(project);
        await RefreshProjectSummaryAsync();
    }

    public async Task OpenProjectAsync(string root)
    {
        var project = await projectService.OpenAsync(root);
        SetSelectedProject(project, Path.GetFullPath(root));
        await RememberCurrentProjectAsync(project);
        var resumed = await submissions.ResumeProjectAsync(ProjectLocation);
        if (resumed > 0)
        {
            CurrentWorkMessage = $"Resuming {resumed} interrupted submission(s) in the background.";
        }
        await RefreshJobDashboardAsync();
        await RefreshProjectSummaryAsync();
    }

    public async Task QueueAndProcessAsync(SubmissionDefinition submission)
    {
        if (_projectId is null || !HasProject)
        {
            throw new InvalidOperationException("Open a project before adding material.");
        }

        CurrentWorkMessage = "Reading selected documents…";
        try
        {
            var queued = await submissions.QueueSubmissionAsync(_projectId.Value, ProjectLocation, submission);
            _activeJobId = queued.JobId;
            CanCancelCurrentWork = true;
            var outcome = await queued.Completion;
            TotalDocuments += outcome.Documents.Count;
            ReviewRequiredDocuments += outcome.Documents.Count(document => document.RequiresReview);
            UnsupportedDocuments += outcome.UnsupportedCount;
            CurrentWorkMessage = outcome.Documents.Count == 0
                ? "No eligible documents were found. The original selection was not changed."
                : $"Processing finished. {outcome.Documents.Count(document => document.SanitizedRelativePath is not null)} document(s) are ready for review.";
        }
        catch
        {
            CurrentWorkMessage = "Processing stopped. Originals already copied into the project remain safe.";
            throw;
        }
        finally
        {
            _activeJobId = null;
            CanCancelCurrentWork = false;
            await RefreshJobDashboardAsync();
        }
    }

    public async Task RefreshJobDashboardAsync()
    {
        if (!HasProject || !Directory.Exists(ProjectLocation))
        {
            return;
        }

        var records = await submissions.GetProjectJobsAsync(ProjectLocation);
        ProcessingDocuments = records
            .SelectMany(job => job.Documents)
            .Count(document => IsProcessing(document.Stage));
        var selectedJobId = SelectedJob?.JobId;
        var refreshedJobs = records
            .Take(20)
            .Select(record => new ProjectJobItemViewModel(record))
            .ToArray();

        for (var index = 0; index < refreshedJobs.Length; index++)
        {
            var refreshedJob = refreshedJobs[index];
            var existingIndex = -1;
            for (var candidateIndex = index; candidateIndex < ProjectJobs.Count; candidateIndex++)
            {
                if (ProjectJobs[candidateIndex].JobId == refreshedJob.JobId)
                {
                    existingIndex = candidateIndex;
                    break;
                }
            }

            if (existingIndex < 0)
            {
                ProjectJobs.Insert(index, refreshedJob);
                continue;
            }

            if (existingIndex != index)
            {
                ProjectJobs.Move(existingIndex, index);
            }

            if (!ProjectJobs[index].HasSameDisplayState(refreshedJob))
            {
                ProjectJobs[index] = refreshedJob;
            }
        }

        while (ProjectJobs.Count > refreshedJobs.Length)
        {
            ProjectJobs.RemoveAt(ProjectJobs.Count - 1);
        }

        var refreshedSelection = ProjectJobs.FirstOrDefault(job => job.JobId == selectedJobId);
        if (!ReferenceEquals(SelectedJob, refreshedSelection))
        {
            SelectedJob = refreshedSelection;
        }
    }

    public async Task SearchAsync()
    {
        SearchResults.Clear();
        if (!HasProject || string.IsNullOrWhiteSpace(SearchText)) return;
        foreach (var result in await catalog.SearchAsync(ProjectLocation, SearchText))
            SearchResults.Add(new CatalogSearchItemViewModel(result));
        CurrentWorkMessage = SearchResults.Count == 0 ? "No approved documents matched the search." : $"Found {SearchResults.Count} approved document(s).";
    }

    public async Task RebuildSearchIndexAsync()
    {
        if (!HasProject) return;
        await catalog.RebuildProjectAsync(ProjectLocation);
        CurrentWorkMessage = "The local search index was rebuilt from portable project files.";
    }

    public Task OpenSelectedRecentProjectAsync() => SelectedRecentProject is null
        ? Task.CompletedTask
        : OpenProjectAsync(SelectedRecentProject.ProjectPath);

    public async Task RenameCurrentProjectAsync(string name)
    {
        if (!HasProject) return;
        var project = await projectService.RenameAsync(ProjectLocation, name);
        SetSelectedProject(project, ProjectLocation);
        await RememberCurrentProjectAsync(project);
    }

    public async Task SetCurrentProjectArchivedAsync(bool archived)
    {
        if (!HasProject) return;
        var project = await projectService.SetArchivedAsync(ProjectLocation, archived);
        SetSelectedProject(project, ProjectLocation);
        await RememberCurrentProjectAsync(project);
        CurrentWorkMessage = archived ? "Project archived. Its folder and documents were not changed or deleted." : "Project restored to the active recent-project list.";
    }

    public async Task RemoveSelectedRecentProjectAsync()
    {
        if (SelectedRecentProject is null) return;
        RecentProjects.Remove(SelectedRecentProject);
        SelectedRecentProject = null;
        await SaveRecentProjectsAsync();
    }

    private async Task RememberCurrentProjectAsync(ProjectManifest project)
    {
        var existing = RecentProjects.FirstOrDefault(item => string.Equals(item.ProjectPath, ProjectLocation, StringComparison.OrdinalIgnoreCase));
        if (existing is not null) RecentProjects.Remove(existing);
        var item = new RecentProjectItemViewModel(new RecentProject(ProjectLocation, project.DisplayName, project.IsArchived, DateTimeOffset.UtcNow));
        RecentProjects.Insert(0, item);
        SelectedRecentProject = item;
        await SaveRecentProjectsAsync();
    }

    private Task SaveRecentProjectsAsync() => recentProjects.SaveAsync(RecentProjects.Select(item => item.Record).ToArray());

    private async Task RefreshProjectSummaryAsync()
    {
        if (!HasProject) return;
        var catalogPath = Path.Combine(ProjectLocation, "index", "catalog.jsonl");
        ApprovedDocuments = File.Exists(catalogPath) ? (await File.ReadAllLinesAsync(catalogPath)).Count(line => !string.IsNullOrWhiteSpace(line)) : 0;
        var pending = Path.Combine(ProjectLocation, "review", "pending");
        ReviewRequiredDocuments = Directory.Exists(pending) ? Directory.EnumerateFiles(pending, "*.json").Count() : 0;
        var jobs = await submissions.GetProjectJobsAsync(ProjectLocation);
        ProcessingDocuments = jobs.SelectMany(job => job.Documents).Count(document => IsProcessing(document.Stage));
        UnsupportedDocuments = jobs.SelectMany(job => job.Documents).Count(document => document.Stage == DocumentProgressStage.Unsupported);
        TotalDocuments = ApprovedDocuments + ReviewRequiredDocuments + UnsupportedDocuments;
    }

    public async Task RetrySelectedJobAsync()
    {
        if (!HasProject || SelectedJob is not { CanRetry: true } selected)
        {
            return;
        }

        CurrentWorkMessage = $"Retrying {selected.SubmissionName}…";
        var queued = await submissions.RetryAsync(ProjectLocation, selected.JobId);
        _activeJobId = queued.JobId;
        CanCancelCurrentWork = true;
        try
        {
            var outcome = await queued.Completion;
            CurrentWorkMessage = $"Retry finished. {outcome.Documents.Count(document => document.SanitizedRelativePath is not null)} document(s) are ready for review.";
        }
        finally
        {
            _activeJobId = null;
            CanCancelCurrentWork = false;
            await RefreshJobDashboardAsync();
        }
    }

    public void CancelCurrentWork()
    {
        if (_activeJobId is not { } jobId || !submissions.Cancel(jobId))
        {
            return;
        }

        CurrentWorkMessage = "Canceling current processing… Originals will remain safe.";
        CanCancelCurrentWork = false;
    }

    public void ApplyReviewDecisions(int approved, int rejected)
    {
        ApprovedDocuments += approved;
        ReviewRequiredDocuments = Math.Max(0, ReviewRequiredDocuments - approved - rejected);
        CurrentWorkMessage = approved + rejected == 0
            ? CurrentWorkMessage
            : $"Review updated: {approved} approved, {rejected} rejected.";
    }

    public Task<IReadOnlyList<string>> GetAvailableExportDisciplinesAsync(CancellationToken cancellationToken = default) =>
        HasProject
            ? exporter.GetAvailableDisciplinesAsync(ProjectLocation, cancellationToken)
            : Task.FromResult<IReadOnlyList<string>>([]);

    public async Task<AiWorkspaceExportResult> PrepareWorkspaceAsync(
        string destinationParent,
        string? purpose,
        string? summary,
        IReadOnlySet<string>? disciplines = null,
        bool includeVisuals = true,
        CancellationToken cancellationToken = default)
    {
        if (!HasProject)
        {
            throw new InvalidOperationException("Open a project before preparing an AI workspace.");
        }

        CurrentWorkMessage = "Checking approved documents and preparing the AI workspace…";
        var result = await exporter.ExportAsync(
            ProjectLocation,
            new AiWorkspaceExportOptions(destinationParent, purpose, summary, disciplines, includeVisuals),
            cancellationToken);
        CurrentWorkMessage = $"AI workspace created with {result.DocumentCount} approved document(s).";
        return result;
    }

    private static bool IsProcessing(DocumentProgressStage stage) =>
        stage is DocumentProgressStage.Waiting
            or DocumentProgressStage.Validating
            or DocumentProgressStage.CopyingOriginal
            or DocumentProgressStage.Reading
            or DocumentProgressStage.Sanitizing
            or DocumentProgressStage.Verifying;

    private void SetSelectedProject(ProjectManifest project, string root)
    {
        _projectId = project.ProjectId;
        ProjectName = project.DisplayName;
        ProjectLocation = root;
        HasProject = true;
    }
}

public sealed class ProjectJobItemViewModel(JobRecord job)
{
    public Guid JobId { get; } = job.JobId;
    public string SubmissionName { get; } = job.SubmissionName;
    public string Status { get; } = job.Status.ToString();
    public bool CanRetry { get; } = job.Status is JobStatus.Failed or JobStatus.Canceled;
    public string Detail { get; } = job.Documents.Count == 0
        ? "Waiting for document discovery"
        : job.FailureMessage ?? $"{job.Documents.Count(document => document.Stage is DocumentProgressStage.Completed or DocumentProgressStage.AwaitingReview)} of {job.Documents.Count} document(s) processed";
    public string CurrentDocument { get; } = job.Documents.FirstOrDefault(document => document.Stage is not DocumentProgressStage.Completed and not DocumentProgressStage.AwaitingReview)?.StatusMessage
        ?? "No active document";
    public string DocumentHistory { get; } = job.Documents.Count == 0
        ? "No documents were discovered."
        : string.Join(Environment.NewLine, job.Documents.Select(document =>
            $"{document.SourceRelativePath} — {document.StatusMessage} ({document.PercentComplete}%) — {document.UpdatedUtc.LocalDateTime:g}"));

    public bool HasSameDisplayState(ProjectJobItemViewModel other) =>
        JobId == other.JobId
        && SubmissionName == other.SubmissionName
        && Status == other.Status
        && CanRetry == other.CanRetry
        && Detail == other.Detail
        && CurrentDocument == other.CurrentDocument
        && DocumentHistory == other.DocumentHistory;
}

public sealed class CatalogSearchItemViewModel(CatalogSearchResult result)
{
    public string DocumentId { get; } = result.DocumentId;
    public string Title { get; } = result.Title;
    public string Revision { get; } = string.IsNullOrWhiteSpace(result.Revision) ? "Revision not specified" : $"Revision {result.Revision}";
    public string Snippet { get; } = result.Snippet;
}

public sealed class RecentProjectItemViewModel(RecentProject project)
{
    public RecentProject Record { get; } = project;
    public string ProjectPath { get; } = project.ProjectPath;
    public string DisplayName { get; } = project.DisplayName;
    public string Status { get; } = project.IsArchived ? "Archived" : "Active";
}
