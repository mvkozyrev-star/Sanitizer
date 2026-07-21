using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Processing.Documents;

public sealed record SanitizedVisualPage(
    int PageNumber,
    string OriginalOcrText,
    string SanitizedOcrText,
    byte[] OriginalPng,
    byte[] SanitizedPng,
    bool VerificationPassed,
    int RedactionCount);

public sealed record ManualVisualRedactionResult(byte[] SanitizedPng, bool VerificationPassed);

public interface IVisualSanitizationService
{
    bool IsAvailable { get; }
    Task<IReadOnlyList<SanitizedVisualPage>> SanitizeAsync(
        string sourcePath,
        DocumentFormat format,
        IReadOnlyList<SanitizationRule> rules,
        CancellationToken cancellationToken = default);
    Task<ManualVisualRedactionResult> RedactRegionAsync(
        byte[] sanitizedPng,
        double leftFraction,
        double topFraction,
        double widthFraction,
        double heightFraction,
        string? replacement,
        IReadOnlyList<SanitizationRule> rules,
        CancellationToken cancellationToken = default);
}

public sealed class UnavailableVisualSanitizationService : IVisualSanitizationService
{
    public bool IsAvailable => false;
    public Task<IReadOnlyList<SanitizedVisualPage>> SanitizeAsync(string sourcePath, DocumentFormat format, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException("Local OCR is not available on this Windows installation.");
    public Task<ManualVisualRedactionResult> RedactRegionAsync(byte[] sanitizedPng, double leftFraction, double topFraction, double widthFraction, double heightFraction, string? replacement, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException("Local OCR is not available on this Windows installation.");
}
