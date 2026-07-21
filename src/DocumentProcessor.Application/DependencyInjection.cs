using DocumentProcessor.Application.Projects;
using DocumentProcessor.Application.Submissions;
using Microsoft.Extensions.DependencyInjection;

namespace DocumentProcessor.Application;

public static class DependencyInjection
{
    public static IServiceCollection AddApplication(this IServiceCollection services) =>
        services
            .AddSingleton<ProjectService>()
            .AddSingleton<SubmissionService>();
}

