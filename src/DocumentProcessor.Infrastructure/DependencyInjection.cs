using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Infrastructure.Processing;
using DocumentProcessor.Infrastructure.Review;
using Microsoft.Extensions.DependencyInjection;
using DocumentProcessor.Processing.Documents;

namespace DocumentProcessor.Infrastructure;

public static class DependencyInjection
{
    public static IServiceCollection AddInfrastructure(this IServiceCollection services) =>
        services
#if WINDOWS
            .AddSingleton<IVisualSanitizationService, WindowsVisualSanitizationService>()
#else
            .AddSingleton<IVisualSanitizationService, UnavailableVisualSanitizationService>()
#endif
            .AddSingleton<IncompleteArtifactQuarantine>()
            .AddSingleton<ISubmissionProcessingService, LocalSubmissionProcessingService>()
            .AddSingleton<ITextReviewService, LocalTextReviewService>()
            .AddSingleton<BoundedSubmissionQueue>()
            .AddSingleton<ISubmissionQueue>(provider => provider.GetRequiredService<BoundedSubmissionQueue>())
            .AddHostedService(provider => provider.GetRequiredService<BoundedSubmissionQueue>());
}
