using Microsoft.Extensions.DependencyInjection;

namespace DocumentProcessor.Export;

public static class DependencyInjection
{
    public static IServiceCollection AddWorkspaceExport(this IServiceCollection services) =>
        services.AddSingleton<IAiWorkspaceExportService, AiWorkspaceExportService>();
}
