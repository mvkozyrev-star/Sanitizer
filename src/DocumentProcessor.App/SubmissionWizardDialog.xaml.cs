using DocumentProcessor.Core.Submissions;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace DocumentProcessor.App;

public sealed partial class SubmissionWizardDialog : ContentDialog
{
    private readonly nint _windowHandle;

    public SubmissionWizardViewModel ViewModel { get; }
    internal SubmissionDefinition? Submission { get; private set; }
    public double Step1Opacity => ViewModel.CurrentStep == 1 ? 1 : 0.55;
    public double Step2Opacity => ViewModel.CurrentStep == 2 ? 1 : 0.55;
    public double Step3Opacity => ViewModel.CurrentStep == 3 ? 1 : 0.55;
    public double Step4Opacity => ViewModel.CurrentStep == 4 ? 1 : 0.55;

    public SubmissionWizardDialog(SubmissionWizardViewModel viewModel, nint windowHandle)
    {
        ViewModel = viewModel;
        _windowHandle = windowHandle;
        InitializeComponent();
        UpdateButtons();
    }

    private async void AddFiles_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FileOpenPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, _windowHandle);
        var files = await picker.PickMultipleFilesAsync();
        foreach (var file in files)
        {
            await ViewModel.AddSourceAsync(file.Path, SubmissionSourceKind.File);
        }
    }

    private async void AddFolder_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FolderPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add("*");
        InitializeWithWindow.Initialize(picker, _windowHandle);
        var folder = await picker.PickSingleFolderAsync();
        if (folder is not null)
        {
            await ViewModel.AddSourceAsync(folder.Path, SubmissionSourceKind.Folder, includeSubfolders: true);
        }
    }

    private async void RemoveSource_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: SubmissionSourceItemViewModel source })
        {
            await ViewModel.RemoveSourceAsync(source);
        }
    }

    private void AddRule_Click(object sender, RoutedEventArgs e) => ViewModel.AddRule();

    private void AddBulkRules_Click(object sender, RoutedEventArgs e) => ViewModel.AddBulkRules();
    private void EditRule_Click(object sender, RoutedEventArgs e) => ViewModel.EditSelectedRule();
    private void DuplicateRule_Click(object sender, RoutedEventArgs e) => ViewModel.DuplicateSelectedRule();

    private async void ImportPolicy_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FileOpenPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
        picker.FileTypeFilter.Add(".json"); picker.FileTypeFilter.Add(".csv");
        InitializeWithWindow.Initialize(picker, _windowHandle);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        try { await ViewModel.ImportPolicyAsync(file.Path); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException) { ViewModel.ValidationMessage = $"The policy could not be imported. {exception.Message}"; }
    }

    private async void ExportPolicy_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FileSavePicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary, SuggestedFileName = "sanitization-policy" };
        picker.FileTypeChoices.Add("JSON policy", [".json"]); picker.FileTypeChoices.Add("CSV policy", [".csv"]);
        InitializeWithWindow.Initialize(picker, _windowHandle);
        var file = await picker.PickSaveFileAsync();
        if (file is null) return;
        try { await ViewModel.ExportPolicyAsync(file.Path); ViewModel.ValidationMessage = "Policy exported."; }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { ViewModel.ValidationMessage = $"The policy could not be exported. {exception.Message}"; }
    }

    private void RemoveRule_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: SanitizationRuleItemViewModel rule })
        {
            ViewModel.RemoveRule(rule);
        }
    }

    private void PrimaryButton_Click(ContentDialog sender, ContentDialogButtonClickEventArgs args)
    {
        if (!ViewModel.ValidateStep())
        {
            args.Cancel = true;
            return;
        }

        if (ViewModel.CurrentStep < 4)
        {
            args.Cancel = true;
            ViewModel.CurrentStep++;
            UpdateButtons();
            return;
        }

        try
        {
            Submission = ViewModel.CreateSubmission();
        }
        catch (Exception exception) when (exception is ArgumentException or FileNotFoundException)
        {
            ViewModel.ValidationMessage = exception.Message;
            args.Cancel = true;
        }
    }

    private void SecondaryButton_Click(ContentDialog sender, ContentDialogButtonClickEventArgs args)
    {
        args.Cancel = true;
        if (ViewModel.CurrentStep > 1)
        {
            ViewModel.CurrentStep--;
            UpdateButtons();
        }
    }

    private void UpdateButtons()
    {
        PrimaryButtonText = ViewModel.CurrentStep == 4 ? "Start processing" : "Next";
        IsSecondaryButtonEnabled = ViewModel.CurrentStep > 1;
        Bindings.Update();
    }

    private void DropSurface_DragOver(object sender, DragEventArgs e)
    {
        if (e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = DataPackageOperation.Copy;
            e.DragUIOverride.Caption = "Add to submission";
        }
    }

    private async void DropSurface_Drop(object sender, DragEventArgs e)
    {
        if (!e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            return;
        }

        var items = await e.DataView.GetStorageItemsAsync();
        foreach (var item in items)
        {
            switch (item)
            {
                case StorageFile file:
                    await ViewModel.AddSourceAsync(file.Path, SubmissionSourceKind.File);
                    break;
                case StorageFolder folder:
                    await ViewModel.AddSourceAsync(folder.Path, SubmissionSourceKind.Folder, includeSubfolders: true);
                    break;
            }
        }
    }
}
