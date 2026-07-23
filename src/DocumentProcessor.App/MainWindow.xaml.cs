using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace DocumentProcessor.App;

public sealed partial class MainWindow : Window
{
    private readonly IServiceProvider _services;
    private readonly DispatcherTimer _dashboardTimer = new() { Interval = TimeSpan.FromSeconds(2) };
    private bool _dashboardRefreshInProgress;
    public MainWindowViewModel ViewModel { get; }

    public MainWindow(MainWindowViewModel viewModel, IServiceProvider services)
    {
        ViewModel = viewModel;
        _services = services;
        InitializeComponent();
        _dashboardTimer.Tick += DashboardTimer_Tick;
        _dashboardTimer.Start();
    }

    private async void CreateProject_Click(object sender, RoutedEventArgs e)
    {
        var nameBox = new TextBox { Header = "Project name", PlaceholderText = "Example: Central Utility" };
        var dialog = new ContentDialog
        {
            Title = "Create project",
            Content = nameBox,
            PrimaryButtonText = "Choose location",
            CloseButtonText = "Cancel",
            XamlRoot = Content.XamlRoot,
        };

        if (await dialog.ShowAsync() != ContentDialogResult.Primary || string.IsNullOrWhiteSpace(nameBox.Text))
        {
            return;
        }

        var picker = new FolderPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        var folder = await picker.PickSingleFolderAsync();
        if (folder is null)
        {
            return;
        }

        try
        {
            await ViewModel.CreateProjectAsync(folder.Path, nameBox.Text);
        }
        catch (Exception exception) when (exception is ArgumentException or IOException or UnauthorizedAccessException)
        {
            await ShowErrorAsync("The project could not be created", $"Your selected folder was not changed. {exception.Message}");
        }
    }

    private async void OpenProject_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FolderPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        var folder = await picker.PickSingleFolderAsync();
        if (folder is null)
        {
            return;
        }

        try
        {
            await ViewModel.OpenProjectAsync(folder.Path);
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            await ShowErrorAsync("This project could not be opened", $"Choose a folder containing a valid project.json file. {exception.Message}");
        }
    }

    private async void OpenRecent_Click(object sender, RoutedEventArgs e)
    {
        try { await ViewModel.OpenSelectedRecentProjectAsync(); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException) { await ShowErrorAsync("This recent project is unavailable", $"The shortcut can be removed without deleting any files. {exception.Message}"); }
    }

    private async void RemoveRecent_Click(object sender, RoutedEventArgs e) => await ViewModel.RemoveSelectedRecentProjectAsync();

    private async void RenameProject_Click(object sender, RoutedEventArgs e)
    {
        var box = new TextBox { Header = "Project display name", Text = ViewModel.ProjectName };
        var dialog = new ContentDialog { Title = "Rename project", Content = box, PrimaryButtonText = "Rename", CloseButtonText = "Cancel", XamlRoot = Content.XamlRoot };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        try { await ViewModel.RenameCurrentProjectAsync(box.Text); }
        catch (Exception exception) when (exception is ArgumentException or IOException or UnauthorizedAccessException) { await ShowErrorAsync("The project could not be renamed", $"The project folder was not renamed or deleted. {exception.Message}"); }
    }

    private async void ArchiveProject_Click(object sender, RoutedEventArgs e)
    {
        try { await ViewModel.SetCurrentProjectArchivedAsync(true); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException) { await ShowErrorAsync("The project could not be archived", $"Project documents were not changed. {exception.Message}"); }
    }

    private async void AddMaterial_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new SubmissionWizardDialog(
            _services.GetRequiredService<SubmissionWizardViewModel>(),
            WindowNative.GetWindowHandle(this))
        {
            XamlRoot = Content.XamlRoot,
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || dialog.Submission is null)
        {
            return;
        }

        try
        {
            await ViewModel.QueueAndProcessAsync(dialog.Submission);
        }
        catch (OperationCanceledException)
        {
            // The view model already reports the safe canceled state.
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException or ArgumentException)
        {
            await ShowErrorAsync("Processing could not finish", $"The original files are safe. You can correct the selection and try again. {exception.Message}");
        }
    }

    private async void ReviewDocuments_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var reviewViewModel = _services.GetRequiredService<ReviewQueueViewModel>();
            await reviewViewModel.InitializeAsync(ViewModel.ProjectLocation);
            var dialog = new ReviewQueueDialog(reviewViewModel) { XamlRoot = Content.XamlRoot };
            await dialog.ShowAsync();
            ViewModel.ApplyReviewDecisions(reviewViewModel.ApprovedCount, reviewViewModel.RejectedCount);
        }
        catch (Exception exception)
        {
            await ShowErrorAsync("Review could not continue", $"The project and original documents remain safe. {exception.Message}");
        }
    }

    private async void PrepareWorkspace_Click(object sender, RoutedEventArgs e)
    {
        var purpose = new TextBox { Header = "Purpose", PlaceholderText = "Example: Controls sequence review" };
        var summary = new TextBox { Header = "Optional project summary", AcceptsReturn = true, Height = 100, TextWrapping = TextWrapping.Wrap };
        IReadOnlyList<string> availableDisciplines;
        try
        {
            availableDisciplines = await ViewModel.GetAvailableExportDisciplinesAsync();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            await ShowErrorAsync("The approved disciplines could not be loaded", $"The project was not changed. {exception.Message}");
            return;
        }

        var disciplineChoices = availableDisciplines
            .Select(discipline => (Discipline: discipline, CheckBox: new CheckBox { Content = discipline, IsChecked = true }))
            .ToArray();
        var disciplineSection = new StackPanel { Spacing = 6 };
        disciplineSection.Children.Add(new TextBlock { Text = "Disciplines to include", FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        if (disciplineChoices.Length == 0)
        {
            disciplineSection.Children.Add(new TextBlock
            {
                Text = "No discipline labels are assigned to approved documents. All approved documents will be included.",
                TextWrapping = TextWrapping.Wrap,
                Opacity = 0.68,
            });
        }
        else
        {
            disciplineSection.Children.Add(new TextBlock
            {
                Text = "Select one or more disciplines. All are selected by default.",
                TextWrapping = TextWrapping.Wrap,
                Opacity = 0.68,
            });
            var disciplineList = new StackPanel { Spacing = 2 };
            foreach (var choice in disciplineChoices)
            {
                disciplineList.Children.Add(choice.CheckBox);
            }

            disciplineSection.Children.Add(new ScrollViewer
            {
                Content = disciplineList,
                MaxHeight = 160,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            });
        }

        var includeVisuals = new CheckBox { Content = "Include sanitized drawings and images", IsChecked = true };
        var details = new StackPanel { Spacing = 12 };
        details.Children.Add(purpose);
        details.Children.Add(summary);
        details.Children.Add(disciplineSection);
        details.Children.Add(includeVisuals);
        var dialog = new ContentDialog
        {
            Title = "Prepare AI workspace",
            Content = details,
            PrimaryButtonText = "Choose destination",
            CloseButtonText = "Cancel",
            XamlRoot = Content.XamlRoot,
        };
        foreach (var choice in disciplineChoices)
        {
            choice.CheckBox.Click += (_, _) =>
                dialog.IsPrimaryButtonEnabled = disciplineChoices.Any(item => item.CheckBox.IsChecked == true);
        }

        if (await dialog.ShowAsync() != ContentDialogResult.Primary)
        {
            return;
        }

        var picker = new FolderPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        var folder = await picker.PickSingleFolderAsync();
        if (folder is null)
        {
            return;
        }

        try
        {
            var selectedDisciplines = disciplineChoices
                .Where(choice => choice.CheckBox.IsChecked == true)
                .Select(choice => choice.Discipline)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);
            IReadOnlySet<string>? disciplineFilter = selectedDisciplines.Count == disciplineChoices.Length
                ? null
                : selectedDisciplines;
            var result = await ViewModel.PrepareWorkspaceAsync(folder.Path, purpose.Text, summary.Text, disciplineFilter, includeVisuals.IsChecked == true);
            await new ContentDialog
            {
                Title = "AI workspace is ready",
                Content = $"{result.DocumentCount} approved document(s) were verified and copied to:\n{result.WorkspacePath}",
                CloseButtonText = "Close",
                XamlRoot = Content.XamlRoot,
            }.ShowAsync();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException or InvalidOperationException or ArgumentException)
        {
            await ShowErrorAsync("The AI workspace was not created", $"No partial workspace was published. {exception.Message}");
        }
    }

    private void CancelCurrentWork_Click(object sender, RoutedEventArgs e) => ViewModel.CancelCurrentWork();

    private async void Search_Click(object sender, RoutedEventArgs e)
    {
        try { await ViewModel.SearchAsync(); }
        catch (Exception exception) when (exception is IOException or InvalidDataException) { await ShowErrorAsync("Search is unavailable", $"Rebuild the search index and try again. {exception.Message}"); }
    }

    private async void RebuildSearch_Click(object sender, RoutedEventArgs e)
    {
        try { await ViewModel.RebuildSearchIndexAsync(); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException) { await ShowErrorAsync("The search index could not be rebuilt", $"Portable project files were not changed. {exception.Message}"); }
    }

    private async void RetrySelectedJob_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await ViewModel.RetrySelectedJobAsync();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException or InvalidOperationException)
        {
            await ShowErrorAsync("The submission could not be retried", $"The earlier attempt and all originals remain safe. {exception.Message}");
        }
    }

    private async void DashboardTimer_Tick(object? sender, object e)
    {
        if (_dashboardRefreshInProgress || !ViewModel.HasProject)
        {
            return;
        }

        _dashboardRefreshInProgress = true;
        try
        {
            await ViewModel.RefreshJobDashboardAsync();
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            ViewModel.CurrentWorkMessage = "The job dashboard could not be refreshed. Project files remain unchanged.";
        }
        finally
        {
            _dashboardRefreshInProgress = false;
        }
    }

    private async Task ShowErrorAsync(string title, string message)
    {
        var dialog = new ContentDialog { Title = title, Content = message, CloseButtonText = "Close", XamlRoot = Content.XamlRoot };
        await dialog.ShowAsync();
    }

    private async void Privacy_Click(object sender, RoutedEventArgs e)
    {
        await new ContentDialog
        {
            Title = "Privacy and support",
            Content = "Project documents are processed locally by this app and are not uploaded. Originals remain in the project folder you choose. The app does not include analytics or cloud crash reporting.\n\nLocal operational logs exclude document text and sanitization phrases. Removing the app does not delete project folders selected by you.\n\nFor support, use the support contact shown on the Microsoft Store listing.",
            CloseButtonText = "Close",
            XamlRoot = Content.XamlRoot,
        }.ShowAsync();
    }
}
