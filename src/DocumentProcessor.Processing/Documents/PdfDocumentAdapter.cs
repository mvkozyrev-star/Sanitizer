using System.Text;
using UglyToad.PdfPig;
using UglyToad.PdfPig.DocumentLayoutAnalysis.TextExtractor;

namespace DocumentProcessor.Processing.Documents;

public sealed class PdfDocumentAdapter : IDocumentAdapter
{
    public IReadOnlySet<DocumentFormat> Formats { get; } = new HashSet<DocumentFormat> { DocumentFormat.Pdf };

    public Task<ExtractedDocument> ExtractAsync(string path, CancellationToken cancellationToken = default) => Task.Run(() =>
    {
        cancellationToken.ThrowIfCancellationRequested();
        using var document = PdfDocument.Open(path);
        var builder = new StringBuilder();
        var requiresOcr = false;
        foreach (var page in document.GetPages())
        {
            cancellationToken.ThrowIfCancellationRequested();
            var text = ContentOrderTextExtractor.GetText(page);
            builder.AppendLine($"# Page {page.Number}\n").AppendLine(text).AppendLine();
            requiresOcr |= string.IsNullOrWhiteSpace(text);
        }
        var info = document.Information;
        var metadata = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        Add(metadata, "title", info.Title); Add(metadata, "author", info.Author); Add(metadata, "subject", info.Subject);
        Add(metadata, "keywords", info.Keywords); Add(metadata, "creator", info.Creator); Add(metadata, "producer", info.Producer);
        return new ExtractedDocument(builder.ToString(), metadata, RequiresOcr: requiresOcr, PageOrSheetCount: document.NumberOfPages);
    }, cancellationToken);

    private static void Add(IDictionary<string, string> target, string key, string? value) { if (!string.IsNullOrWhiteSpace(value)) target[key] = value.Trim(); }
}
