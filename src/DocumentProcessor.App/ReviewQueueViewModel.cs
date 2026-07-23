using System.Collections.ObjectModel;
using CommunityToolkit.Mvvm.ComponentModel;
using DocumentProcessor.Application.Abstractions;
using Microsoft.UI.Xaml.Media.Imaging;

namespace DocumentProcessor.App;

public sealed partial class ReviewQueueViewModel(ITextReviewService reviews) : ObservableObject
{
    private string? _projectRoot;

    public ObservableCollection<ReviewItemViewModel> Items { get; } = [];
    public ObservableCollection<ReviewOccurrenceItemViewModel> Occurrences { get; } = [];
    public ObservableCollection<ReviewVisualPageItemViewModel> VisualPages { get; } = [];

    [ObservableProperty]
    public partial ReviewVisualPageItemViewModel? SelectedVisualPage { get; set; }

    [ObservableProperty]
    public partial bool HasVisualPages { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanApprove))]
    [NotifyPropertyChangedFor(nameof(HasSelection))]
    public partial ReviewItemViewModel? SelectedItem { get; set; }

    [ObservableProperty]
    public partial string OriginalContent { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string SanitizedContent { get; set; } = string.Empty;

    [ObservableProperty]
    public partial string StatusMessage { get; set; } = "Select a document to compare both versions.";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanRestoreOccurrence))]
    public partial ReviewOccurrenceItemViewModel? SelectedOccurrence { get; set; }

    public bool CanApprove => SelectedItem?.CanApprove == true;
    public bool CanApproveAny => Items.Any(item => item.CanApprove);
    public bool HasSelection => SelectedItem is not null;
    public bool CanRestoreOccurrence => SelectedItem is not null && SelectedOccurrence is { IsRestored: false };
    public int ApprovedCount { get; private set; }
    public int RejectedCount { get; private set; }

    public async Task InitializeAsync(string projectRoot)
    {
        _projectRoot = projectRoot;
        Items.Clear();
        foreach (var document in await reviews.GetPendingAsync(projectRoot))
        {
            Items.Add(new ReviewItemViewModel(document));
        }

        OnPropertyChanged(nameof(CanApproveAny));
        StatusMessage = Items.Count == 0 ? "No documents are waiting for review." : "Select a document to compare both versions.";
    }

    public async Task SelectAsync(ReviewItemViewModel? item)
    {
        SelectedItem = item;
        if (item is null || _projectRoot is null)
        {
            OriginalContent = string.Empty;
            SanitizedContent = string.Empty;
            Occurrences.Clear();
            SelectedOccurrence = null;
            VisualPages.Clear();
            HasVisualPages = false;
            return;
        }

        var content = await reviews.LoadContentAsync(_projectRoot, item.ReviewId);
        OriginalContent = content.OriginalContent;
        SanitizedContent = content.SanitizedContent;
        VisualPages.Clear();
        var originalPaths = content.OriginalVisualPaths ?? [];
        var sanitizedPaths = content.SanitizedVisualPaths ?? [];
        for (var index = 0; index < Math.Min(originalPaths.Count, sanitizedPaths.Count); index++)
            VisualPages.Add(new ReviewVisualPageItemViewModel(index + 1, originalPaths[index], sanitizedPaths[index]));
        HasVisualPages = VisualPages.Count > 0;
        SelectedVisualPage = VisualPages.FirstOrDefault();
        Occurrences.Clear();
        foreach (var occurrence in await reviews.GetOccurrencesAsync(_projectRoot, item.ReviewId))
        {
            Occurrences.Add(new ReviewOccurrenceItemViewModel(occurrence));
        }
        StatusMessage = item.StatusMessage;
    }

    public async Task RestoreSelectedOccurrenceAsync(bool applyToMatchingOccurrences)
    {
        if (_projectRoot is null || SelectedItem is null || SelectedOccurrence is null)
        {
            return;
        }

        await reviews.RestoreOccurrenceAsync(
            _projectRoot,
            SelectedItem.ReviewId,
            SelectedOccurrence.RuleId,
            SelectedOccurrence.SourceStart,
            applyToMatchingOccurrences);
        var selectedDocument = SelectedItem;
        await SelectAsync(selectedDocument);
        StatusMessage = applyToMatchingOccurrences
            ? "All matching occurrences were restored and recorded as safe for this document."
            : "The selected occurrence was restored and recorded as safe for this document.";
    }

    public async Task ApproveAsync()
    {
        if (_projectRoot is null || SelectedItem is null)
        {
            return;
        }

        var item = SelectedItem;
        await reviews.ApproveAsync(_projectRoot, item.ReviewId);
        Items.Remove(item);
        OnPropertyChanged(nameof(CanApproveAny));
        ApprovedCount++;
        await SelectAsync(null);
        StatusMessage = "Document approved. Its sanitized record was added to the portable catalog.";
    }

    public async Task RejectAsync()
    {
        if (_projectRoot is null || SelectedItem is null)
        {
            return;
        }

        var item = SelectedItem;
        await reviews.RejectAsync(_projectRoot, item.ReviewId);
        Items.Remove(item);
        OnPropertyChanged(nameof(CanApproveAny));
        RejectedCount++;
        await SelectAsync(null);
        StatusMessage = "Document rejected and moved to Requires Review.";
    }

    public async Task ApproveAllVerifiedAsync()
    {
        if (_projectRoot is null) return;
        var approved = await reviews.ApproveAllVerifiedAsync(_projectRoot);
        ApprovedCount += approved;
        await InitializeAsync(_projectRoot);
        StatusMessage = approved == 0 ? "No pending documents currently qualify for batch approval." : $"Approved {approved} fully verified document(s).";
    }

    public async Task AddVisualRedactionAsync(double left, double top, double width, double height, string? replacement)
    {
        if (_projectRoot is null || SelectedItem is null || SelectedVisualPage is null) return;
        await reviews.AddVisualRedactionAsync(_projectRoot, SelectedItem.ReviewId, SelectedVisualPage.PageNumber, left, top, width, height, replacement);
        var selected = SelectedItem;
        await InitializeAsync(_projectRoot);
        var refreshed = Items.FirstOrDefault(item => item.ReviewId == selected.ReviewId);
        await SelectAsync(refreshed);
        StatusMessage = "The selected region was permanently rewritten and OCR verification was rerun.";
    }
}

public sealed class ReviewItemViewModel(PendingReviewDocument document)
{
    public string ReviewId { get; } = document.ReviewId;
    public string DocumentId { get; } = document.DocumentId;
    public bool CanApprove { get; } = document.CanApprove;
    public string StatusMessage { get; } = document.StatusMessage;
    public string VerificationLabel => CanApprove ? "Verification passed" : "Approval blocked";
}

public sealed class ReviewOccurrenceItemViewModel(ReviewOccurrence occurrence)
{
    public Guid RuleId { get; } = occurrence.RuleId;
    public int SourceStart { get; } = occurrence.SourceStart;
    public bool IsRestored { get; } = occurrence.IsRestored;
    public string Description => $"{occurrence.Action} at character {occurrence.SourceStart + 1} ({occurrence.SourceLength} characters)";
    public string Decision => IsRestored ? "Restored and marked safe" : occurrence.Replacement is null ? "Removed" : $"Replaced with {occurrence.Replacement}";
}

public sealed class ReviewVisualPageItemViewModel
{
    public ReviewVisualPageItemViewModel(int pageNumber, string originalPath, string sanitizedPath)
    {
        PageNumber = pageNumber;
        PageLabel = $"Page or image {pageNumber}";
        Original = new BitmapImage(new Uri(originalPath));
        Sanitized = new BitmapImage(new Uri(sanitizedPath));
    }
    public string PageLabel { get; }
    public int PageNumber { get; }
    public BitmapImage Original { get; }
    public BitmapImage Sanitized { get; }
}
