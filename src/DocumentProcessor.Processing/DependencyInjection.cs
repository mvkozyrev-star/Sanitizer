using DocumentProcessor.Processing.Discovery;
using DocumentProcessor.Processing.Documents;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;
using DocumentProcessor.Processing.Security;
using Microsoft.Extensions.DependencyInjection;

namespace DocumentProcessor.Processing;

public static class DependencyInjection
{
    public static IServiceCollection AddProcessing(this IServiceCollection services) =>
        services
            .AddSingleton<FileDiscoveryService>()
            .AddSingleton<SourceFileService>()
            .AddSingleton<TextDocumentAdapter>()
            .AddSingleton<IDocumentAdapter>(provider => provider.GetRequiredService<TextDocumentAdapter>())
            .AddSingleton<IDocumentAdapter, OpenXmlDocumentAdapter>()
            .AddSingleton<IDocumentAdapter, PdfDocumentAdapter>()
            .AddSingleton<DocumentAdapterRegistry>()
            .AddSingleton<DocumentFormatDetector>()
            .AddSingleton<TextSanitizationEngine>()
            .AddSingleton<TextProhibitedTermVerifier>()
            .AddSingleton<SecureZipExtractor>();
}
