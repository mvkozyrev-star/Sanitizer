using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace DocumentProcessor.App;

public sealed partial class ReviewQueueDialog : ContentDialog
{
    private bool _batchApprovalInProgress;
    private bool _visualRedactionInProgress;

    public ReviewQueueViewModel ViewModel { get; }

    public ReviewQueueDialog(ReviewQueueViewModel viewModel)
    {
        ViewModel = viewModel;
        InitializeComponent();
    }

    private async void Documents_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        try
        {
            await ViewModel.SelectAsync((sender as ListView)?.SelectedItem as ReviewItemViewModel);
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"The selected review document could not be loaded. {exception.Message}";
        }
    }

    private async void Approve_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.ApproveAsync();
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"Approval stopped safely. {exception.Message}";
        }
    }

    private void CancelApproveAll_Click(object sender, RoutedEventArgs e) => ApproveAllFlyout.Hide();

    private async void ConfirmApproveAll_Click(object sender, RoutedEventArgs e)
    {
        if (_batchApprovalInProgress)
        {
            return;
        }

        _batchApprovalInProgress = true;
        ConfirmApproveAllButton.IsEnabled = false;
        try
        {
            await ViewModel.ApproveAllVerifiedAsync();
            ApproveAllFlyout.Hide();
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"Batch approval stopped safely. {exception.Message}";
            ApproveAllFlyout.Hide();
        }
        finally
        {
            ConfirmApproveAllButton.IsEnabled = true;
            _batchApprovalInProgress = false;
        }
    }

    private void CancelVisualRedaction_Click(object sender, RoutedEventArgs e) => VisualRedactionFlyout.Hide();

    private async void ApplyVisualRedaction_Click(object sender, RoutedEventArgs e)
    {
        if (_visualRedactionInProgress)
        {
            return;
        }

        _visualRedactionInProgress = true;
        ApplyVisualRedactionButton.IsEnabled = false;
        try
        {
            await ViewModel.AddVisualRedactionAsync(
                RedactionLeft.Value,
                RedactionTop.Value,
                RedactionWidth.Value,
                RedactionHeight.Value,
                RedactionReplacement.Text);
            VisualRedactionFlyout.Hide();
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"Visual redaction stopped safely. {exception.Message}";
            VisualRedactionFlyout.Hide();
        }
        finally
        {
            ApplyVisualRedactionButton.IsEnabled = true;
            _visualRedactionInProgress = false;
        }
    }

    private async void Reject_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RejectAsync();
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"Rejection stopped safely. {exception.Message}";
        }
    }

    private async void RestoreOccurrence_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RestoreSelectedOccurrenceAsync(applyToMatchingOccurrences: false);
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"The occurrence was not restored. {exception.Message}";
        }
    }

    private async void RestoreAllMatching_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RestoreSelectedOccurrenceAsync(applyToMatchingOccurrences: true);
        }
        catch (Exception exception)
        {
            ViewModel.StatusMessage = $"The matching occurrences were not restored. {exception.Message}";
        }
    }
}
