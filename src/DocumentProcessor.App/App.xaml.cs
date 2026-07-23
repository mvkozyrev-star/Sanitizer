using DocumentProcessor.Application;
using DocumentProcessor.Infrastructure;
using DocumentProcessor.Export;
using DocumentProcessor.Processing;
using DocumentProcessor.Storage;
using Microsoft.UI;
using Microsoft.UI.Windowing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.UI.Xaml;
using Serilog;
using System.Runtime.InteropServices;
using Windows.Graphics;

namespace DocumentProcessor.App;

public partial class App : Microsoft.UI.Xaml.Application
{
    private readonly IHost _host;
    private Window? _window;

    public App()
    {
        InitializeComponent();
        var logDirectory = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DocumentProcessor", "Logs");
        _host = Host.CreateDefaultBuilder()
            .UseSerilog((_, configuration) => configuration
                .MinimumLevel.Information()
                .WriteTo.File(Path.Combine(logDirectory, "application-.log"), rollingInterval: RollingInterval.Day))
            .ConfigureServices(services => services
                .AddApplication()
                .AddStorage()
                .AddProcessing()
                .AddWorkspaceExport()
                .AddInfrastructure()
                .AddSingleton<MainWindowViewModel>()
                .AddSingleton<RecentProjectStore>()
                .AddSingleton<PolicyFileService>()
                .AddTransient<SubmissionWizardViewModel>()
                .AddTransient<ReviewQueueViewModel>())
            .Build();
    }

    protected override async void OnLaunched(LaunchActivatedEventArgs args)
    {
        await _host.StartAsync();
        var viewModel = _host.Services.GetRequiredService<MainWindowViewModel>();
        await viewModel.InitializeAsync();
        _window = new MainWindow(viewModel, _host.Services);
        _window.Closed += async (_, _) => await _host.StopAsync(TimeSpan.FromSeconds(5));
        _window.Activate();
        ConfigureInitialWindow(_window);
    }

    private static void ConfigureInitialWindow(Window window)
    {
        var windowHandle = WinRT.Interop.WindowNative.GetWindowHandle(window);
        var windowId = Win32Interop.GetWindowIdFromWindow(windowHandle);
        var appWindow = AppWindow.GetFromWindowId(windowId);
        var displayArea = DisplayArea.GetFromWindowId(windowId, DisplayAreaFallback.Primary);
        var workArea = displayArea.WorkArea;
        var scale = Math.Max(1.0, GetDpiForWindow(windowHandle) / 96.0);
        var desiredWidth = (int)Math.Round(1400 * scale);
        var desiredHeight = (int)Math.Round(900 * scale);
        const int edgeMargin = 48;
        var availableWidth = Math.Max(640, workArea.Width - edgeMargin * 2);
        var availableHeight = Math.Max(480, workArea.Height - edgeMargin * 2);

        if (desiredWidth > availableWidth || desiredHeight > availableHeight)
        {
            if (appWindow.Presenter is OverlappedPresenter presenter)
            {
                presenter.Maximize();
            }

            return;
        }

        var size = new SizeInt32(desiredWidth, desiredHeight);
        appWindow.Resize(size);
        appWindow.Move(new PointInt32(
            workArea.X + (workArea.Width - size.Width) / 2,
            workArea.Y + (workArea.Height - size.Height) / 2));
    }

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr windowHandle);
}
