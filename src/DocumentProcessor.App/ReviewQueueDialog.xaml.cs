using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace DocumentProcessor.App;

public sealed partial class ReviewQueueDialog : ContentDialog
{
    public ReviewQueueViewModel ViewModel { get; }

    public ReviewQueueDialog(ReviewQueueViewModel viewModel)
    {
        ViewModel = viewModel;
        InitializeComponent();
    }

    private async void Documents_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        await ViewModel.SelectAsync((sender as ListView)?.SelectedItem as ReviewItemViewModel);
    }

    private async void Approve_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.ApproveAsync();
        }
        catch (Exception exception) when (exception is InvalidOperationException or IOException or InvalidDataException)
        {
            ViewModel.StatusMessage = exception.Message;
        }
    }

    private async void ApproveAll_Click(object sender, RoutedEventArgs e)
    {
        var confirmation = new ContentDialog { Title = "Approve all verified documents?", Content = "Only documents that passed every selected verification target will be approved. Blocked documents remain pending.", PrimaryButtonText = "Approve verified", CloseButtonText = "Cancel", XamlRoot = XamlRoot };
        if (await confirmation.ShowAsync() != ContentDialogResult.Primary) return;
        try { await ViewModel.ApproveAllVerifiedAsync(); }
        catch (Exception exception) when (exception is InvalidOperationException or IOException or InvalidDataException) { ViewModel.StatusMessage = exception.Message; }
    }

    private async void AddVisualRedaction_Click(object sender, RoutedEventArgs e)
    {
        var left = new NumberBox { Header = "From left edge (%)", Minimum = 0, Maximum = 99, Value = 10, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var top = new NumberBox { Header = "From top edge (%)", Minimum = 0, Maximum = 99, Value = 10, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var width = new NumberBox { Header = "Region width (%)", Minimum = 1, Maximum = 100, Value = 20, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var height = new NumberBox { Header = "Region height (%)", Minimum = 1, Maximum = 100, Value = 10, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var replacement = new TextBox { Header = "Optional mask text", PlaceholderText = "Leave blank for a solid redaction" };
        var content = new StackPanel { Spacing = 8 };
        content.Children.Add(new TextBlock { Text = "Describe the rectangle as percentages of the displayed page. The sanitized image will be rewritten; the original is unchanged.", TextWrapping = TextWrapping.Wrap });
        content.Children.Add(left); content.Children.Add(top); content.Children.Add(width); content.Children.Add(height); content.Children.Add(replacement);
        var dialog = new ContentDialog { Title = "Add visual redaction region", Content = content, PrimaryButtonText = "Apply and verify", CloseButtonText = "Cancel", XamlRoot = XamlRoot };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        try { await ViewModel.AddVisualRedactionAsync(left.Value, top.Value, width.Value, height.Value, replacement.Text); }
        catch (Exception exception) when (exception is ArgumentException or IOException or InvalidDataException or InvalidOperationException or NotSupportedException) { ViewModel.StatusMessage = exception.Message; }
    }

    private async void Reject_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RejectAsync();
        }
        catch (Exception exception) when (exception is IOException or InvalidDataException)
        {
            ViewModel.StatusMessage = exception.Message;
        }
    }

    private async void RestoreOccurrence_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RestoreSelectedOccurrenceAsync(applyToMatchingOccurrences: false);
        }
        catch (Exception exception) when (exception is IOException or InvalidDataException or InvalidOperationException)
        {
            ViewModel.StatusMessage = exception.Message;
        }
    }

    private async void RestoreAllMatching_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RestoreSelectedOccurrenceAsync(applyToMatchingOccurrences: true);
        }
        catch (Exception exception) when (exception is IOException or InvalidDataException or InvalidOperationException)
        {
            ViewModel.StatusMessage = exception.Message;
        }
    }
}
