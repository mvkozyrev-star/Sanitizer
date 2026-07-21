using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Storage.Jobs;
using DocumentProcessor.Storage.Projects;
using Microsoft.Extensions.DependencyInjection;
using DocumentProcessor.Storage.Catalog;

namespace DocumentProcessor.Storage;

public static class DependencyInjection
{
    public static IServiceCollection AddStorage(this IServiceCollection services) =>
        services
            .AddSingleton<AtomicFileWriter>()
            .AddSingleton<CatalogDatabase>()
            .AddSingleton<ProjectFileSystem>()
            .AddSingleton<IProjectRepository>(provider => provider.GetRequiredService<ProjectFileSystem>())
            .AddSingleton<JsonProjectPolicyStore>()
            .AddSingleton<IProjectPolicyRepository>(provider => provider.GetRequiredService<JsonProjectPolicyStore>())
            .AddSingleton<JsonJobStore>()
            .AddSingleton<IJobRepository>(provider => provider.GetRequiredService<JsonJobStore>());
}
