using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Core.Submissions;
using DocumentProcessor.Processing.Discovery;
using Microsoft.UI.Xaml;

namespace DocumentProcessor.App;

public sealed partial class SubmissionWizardViewModel(FileDiscoveryService discovery, PolicyFileService policyFiles) : ObservableObject
{
    [ObservableProperty]
    public partial int CurrentStep { get; set; } = 1;

    [ObservableProperty]
    public partial string SubmissionName { get; set; } = $"Submission {DateTime.Now:yyyy-MM-dd}";

    [ObservableProperty]
    public partial string ProjectPhase { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string Discipline { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string DocumentStatus { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string Revision { get; set; } = string.Empty;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(RevisionEntryEnabled))]
    public partial bool DetectRevision { get; set; } = true;

    [ObservableProperty]
    public partial DateTimeOffset? IssueDate { get; set; }

    [ObservableProperty]
    public partial string Notes { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string NewRuleFind { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string BulkRuleFind { get; set; } = string.Empty;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasSelectedRule))]
    public partial SanitizationRuleItemViewModel? SelectedRule { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsNewRuleMask))]
    public partial int NewRuleActionIndex { get; set; } = 1;

    [ObservableProperty]
    public partial string NewRuleReplacement { get; set; } = "[CUSTOMER]";

    [ObservableProperty]
    public partial bool NewRuleMatchCase { get; set; }

    [ObservableProperty]
    public partial bool NewRuleWholeWord { get; set; } = true;

    [ObservableProperty]
    public partial bool NewRuleMatchVariations { get; set; }

    [ObservableProperty]
    public partial int NewRuleScopeIndex { get; set; } = 1;

    [ObservableProperty]
    public partial bool TargetContent { get; set; } = true;

    [ObservableProperty]
    public partial bool TargetImages { get; set; }

    [ObservableProperty]
    public partial bool TargetMetadata { get; set; }

    [ObservableProperty]
    public partial bool TargetFileNames { get; set; }

    [ObservableProperty]
    public partial bool TargetFolderNames { get; set; }

    [ObservableProperty]
    public partial string ValidationMessage { get; set; } = string.Empty;

    [ObservableProperty]
    public partial int FileCount { get; set; }

    [ObservableProperty]
    public partial int TemporaryFileCount { get; set; }

    [ObservableProperty]
    public partial int UnsupportedFileCount { get; set; }

    [ObservableProperty]
    public partial long TotalBytes { get; set; }

    public ObservableCollection<SubmissionSourceItemViewModel> Sources { get; } = [];
    public ObservableCollection<SanitizationRuleItemViewModel> Rules { get; } = [];

    public Visibility Step1Visibility => CurrentStep == 1 ? Visibility.Visible : Visibility.Collapsed;
    public Visibility Step2Visibility => CurrentStep == 2 ? Visibility.Visible : Visibility.Collapsed;
    public Visibility Step3Visibility => CurrentStep == 3 ? Visibility.Visible : Visibility.Collapsed;
    public Visibility Step4Visibility => CurrentStep == 4 ? Visibility.Visible : Visibility.Collapsed;
    public bool IsNewRuleMask => NewRuleActionIndex == 1;
    public bool HasSelectedRule => SelectedRule is not null;
    public bool RevisionEntryEnabled => !DetectRevision;
    public string StorageSummary => FormatBytes(TotalBytes);
    public string SourceSummary => $"{FileCount} file(s), {UnsupportedFileCount} not yet supported, {TemporaryFileCount} temporary file(s) excluded";
    public string RuleSummary => Rules.Count == 0 ? "No sanitization rules" : $"{Rules.Count(rule => rule.IsEnabled)} enabled sanitization rule(s)";

    public async Task AddSourceAsync(string path, SubmissionSourceKind kind, bool includeSubfolders = true)
    {
        var fullPath = Path.GetFullPath(path);
        if (Sources.Any(source => string.Equals(source.Path, fullPath, StringComparison.OrdinalIgnoreCase)))
        {
            ValidationMessage = "That file or folder is already selected.";
            return;
        }

        var summary = await discovery.DiscoverAsync(fullPath, includeSubfolders);
        Sources.Add(new SubmissionSourceItemViewModel(fullPath, kind, includeSubfolders, summary.Files.Count, summary.TotalBytes));
        await RefreshSourceSummaryAsync();
        ValidationMessage = string.Empty;
    }

    public async Task RemoveSourceAsync(SubmissionSourceItemViewModel source)
    {
        Sources.Remove(source);
        await RefreshSourceSummaryAsync();
    }

    public bool AddRule()
    {
        var target = SanitizationTarget.None;
        if (TargetContent) target |= SanitizationTarget.DocumentContent;
        if (TargetImages) target |= SanitizationTarget.DrawingsAndImages;
        if (TargetMetadata) target |= SanitizationTarget.Metadata;
        if (TargetFileNames) target |= SanitizationTarget.FileNames;
        if (TargetFolderNames) target |= SanitizationTarget.FolderNames;

        var rule = new SanitizationRule
        {
            RuleId = Guid.NewGuid(),
            Find = NewRuleFind,
            Action = NewRuleActionIndex == 0 ? SanitizationAction.Delete : SanitizationAction.Mask,
            Replacement = NewRuleActionIndex == 1 ? NewRuleReplacement : null,
            MatchCase = NewRuleMatchCase,
            WholeWord = NewRuleWholeWord,
            MatchVariations = NewRuleMatchVariations,
            Scope = (SanitizationScope)Math.Clamp(NewRuleScopeIndex, 0, 2),
            CurrentFilePath = NewRuleScopeIndex == 0 && Sources.Count == 1 && Sources[0].Kind == SubmissionSourceKind.File
                ? Sources[0].Path
                : null,
            Targets = target,
            Precedence = Rules.Count,
        };
        var issues = new SanitizationPolicyValidator().Validate([.. Rules.Select(item => item.ToModel()), rule]);
        var error = issues.FirstOrDefault(issue => issue.Severity == PolicyIssueSeverity.Error && issue.RuleId == rule.RuleId);
        if (error is not null)
        {
            ValidationMessage = error.Message;
            return false;
        }

        Rules.Add(new SanitizationRuleItemViewModel(rule));
        NewRuleFind = string.Empty;
        ValidationMessage = string.Join(' ', issues.Where(issue => issue.Severity == PolicyIssueSeverity.Warning).Select(issue => issue.Message).Distinct());
        OnPropertyChanged(nameof(RuleSummary));
        return true;
    }

    public void RemoveRule(SanitizationRuleItemViewModel rule)
    {
        Rules.Remove(rule);
        OnPropertyChanged(nameof(RuleSummary));
    }

    public void AddBulkRules()
    {
        foreach (var phrase in BulkRuleFind.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Distinct(StringComparer.OrdinalIgnoreCase))
        {
            NewRuleFind = phrase;
            if (!AddRule()) break;
        }
        BulkRuleFind = string.Empty;
    }

    public void DuplicateSelectedRule()
    {
        if (SelectedRule is null) return;
        var copy = SelectedRule.ToModel() with { RuleId = Guid.NewGuid(), Precedence = Rules.Count };
        Rules.Add(new SanitizationRuleItemViewModel(copy));
        OnPropertyChanged(nameof(RuleSummary));
    }

    public void EditSelectedRule()
    {
        if (SelectedRule is null) return;
        var rule = SelectedRule.ToModel();
        NewRuleFind = rule.Find; NewRuleActionIndex = rule.Action == SanitizationAction.Delete ? 0 : 1; NewRuleReplacement = rule.Replacement ?? string.Empty;
        NewRuleMatchCase = rule.MatchCase; NewRuleWholeWord = rule.WholeWord; NewRuleMatchVariations = rule.MatchVariations; NewRuleScopeIndex = (int)rule.Scope;
        TargetContent = rule.Targets.HasFlag(SanitizationTarget.DocumentContent); TargetImages = rule.Targets.HasFlag(SanitizationTarget.DrawingsAndImages);
        TargetMetadata = rule.Targets.HasFlag(SanitizationTarget.Metadata); TargetFileNames = rule.Targets.HasFlag(SanitizationTarget.FileNames); TargetFolderNames = rule.Targets.HasFlag(SanitizationTarget.FolderNames);
        Rules.Remove(SelectedRule); SelectedRule = null; OnPropertyChanged(nameof(RuleSummary));
        ValidationMessage = "The selected rule is loaded in the editor. Make changes, then choose Add rule.";
    }

    public async Task ImportPolicyAsync(string path)
    {
        var imported = await policyFiles.ImportAsync(path);
        var existingIds = Rules.Select(rule => rule.ToModel().RuleId).ToHashSet();
        foreach (var rule in imported)
        {
            var normalized = rule.Scope == SanitizationScope.CurrentFile ? rule with { RuleId = Guid.NewGuid(), Scope = SanitizationScope.Submission, CurrentFilePath = null } : rule;
            if (!existingIds.Add(normalized.RuleId)) normalized = normalized with { RuleId = Guid.NewGuid() };
            Rules.Add(new SanitizationRuleItemViewModel(normalized with { Precedence = Rules.Count }));
        }
        OnPropertyChanged(nameof(RuleSummary));
        ValidationMessage = $"Imported {imported.Count} rule(s). Review them before processing.";
    }

    public Task ExportPolicyAsync(string path) => policyFiles.ExportAsync(path, Rules.Select(rule => rule.ToModel()).ToArray());

    public bool ValidateStep()
    {
        ValidationMessage = string.Empty;
        if (CurrentStep == 1 && Sources.Count == 0)
        {
            ValidationMessage = "Select at least one file or folder.";
            return false;
        }

        if (CurrentStep == 2 && string.IsNullOrWhiteSpace(SubmissionName))
        {
            ValidationMessage = "Enter a submission name.";
            return false;
        }

        if (CurrentStep == 3)
        {
            var issues = new SanitizationPolicyValidator().Validate([.. Rules.Select(rule => rule.ToModel())]);
            var error = issues.FirstOrDefault(issue => issue.Severity == PolicyIssueSeverity.Error);
            if (error is not null)
            {
                ValidationMessage = error.Message;
                return false;
            }

            ValidationMessage = string.Join(' ', issues.Where(issue => issue.Severity == PolicyIssueSeverity.Warning).Select(issue => issue.Message).Distinct());
        }

        return true;
    }

    public SubmissionDefinition CreateSubmission() => SubmissionDefinition.Create(
        new SubmissionMetadata
        {
            Name = SubmissionName,
            ProjectPhase = NullIfWhiteSpace(ProjectPhase),
            Discipline = NullIfWhiteSpace(Discipline),
            DocumentStatus = NullIfWhiteSpace(DocumentStatus),
            Revision = DetectRevision ? null : NullIfWhiteSpace(Revision),
            DetectRevision = DetectRevision,
            IssueDate = IssueDate is null ? null : DateOnly.FromDateTime(IssueDate.Value.Date),
            Notes = NullIfWhiteSpace(Notes),
        },
        [.. Sources.Select(source => source.ToModel())],
        [.. Rules.Select(rule => rule.ToModel())]);

    partial void OnCurrentStepChanged(int value)
    {
        OnPropertyChanged(nameof(Step1Visibility));
        OnPropertyChanged(nameof(Step2Visibility));
        OnPropertyChanged(nameof(Step3Visibility));
        OnPropertyChanged(nameof(Step4Visibility));
        OnPropertyChanged(nameof(SourceSummary));
        OnPropertyChanged(nameof(RuleSummary));
        OnPropertyChanged(nameof(StorageSummary));
    }

    private async Task RefreshSourceSummaryAsync()
    {
        FileCount = 0;
        TemporaryFileCount = 0;
        UnsupportedFileCount = 0;
        TotalBytes = 0;
        foreach (var source in Sources)
        {
            var summary = await discovery.DiscoverAsync(source.Path, source.IncludeSubfolders);
            FileCount += summary.Files.Count - summary.TemporaryFileCount;
            TemporaryFileCount += summary.TemporaryFileCount;
            UnsupportedFileCount += summary.UnsupportedFileCount;
            TotalBytes += summary.TotalBytes;
        }

        OnPropertyChanged(nameof(SourceSummary));
        OnPropertyChanged(nameof(StorageSummary));
    }

    private static string? NullIfWhiteSpace(string value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();

    private static string FormatBytes(long bytes) => bytes switch
    {
        >= 1024L * 1024 * 1024 => $"{bytes / (1024d * 1024 * 1024):0.0} GB",
        >= 1024L * 1024 => $"{bytes / (1024d * 1024):0.0} MB",
        >= 1024 => $"{bytes / 1024d:0.0} KB",
        _ => $"{bytes} bytes",
    };
}

public sealed partial class SubmissionSourceItemViewModel(string path, SubmissionSourceKind kind, bool includeSubfolders, int fileCount, long totalBytes) : ObservableObject
{
    public string Path { get; } = path;
    public SubmissionSourceKind Kind { get; } = kind;
    public bool IncludeSubfolders { get; } = includeSubfolders;
    public int FileCount { get; } = fileCount;
    public long TotalBytes { get; } = totalBytes;
    public string DisplayName => System.IO.Path.GetFileName(Path.TrimEnd(System.IO.Path.DirectorySeparatorChar));
    public string Detail => $"{Kind} · {FileCount} file(s)";

    public SubmissionSource ToModel() => new() { Path = Path, Kind = Kind, IncludeSubfolders = IncludeSubfolders };
}

public sealed partial class SanitizationRuleItemViewModel : ObservableObject
{
    private readonly SanitizationRule _rule;

    public SanitizationRuleItemViewModel(SanitizationRule rule)
    {
        _rule = rule;
        IsEnabled = rule.IsEnabled;
    }

    [ObservableProperty]
    public partial bool IsEnabled { get; set; }

    public string Find => _rule.Find;
    public string Action => _rule.Action.ToString();
    public string Replacement => _rule.Action == SanitizationAction.Mask ? _rule.Replacement ?? string.Empty : "—";
    public string Scope => _rule.Scope.ToString();

    public SanitizationRule ToModel() => _rule with { IsEnabled = IsEnabled };
}
