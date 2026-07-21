using DocumentProcessor.Application;
using DocumentProcessor.Infrastructure;
using DocumentProcessor.Export;
using DocumentProcessor.Processing;
using DocumentProcessor.Storage;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.UI.Xaml;
using Serilog;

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
    }
}
