using System.Text;

namespace DocumentProcessor.Processing.Documents;

public interface IDocumentAdapter
{
    IReadOnlySet<DocumentFormat> Formats { get; }
    Task<ExtractedDocument> ExtractAsync(string path, CancellationToken cancellationToken = default);
}

public sealed record ExtractedImage(string Name, string MediaType, byte[] Content);

public sealed record ExtractedDocument(
    string Markdown,
    IReadOnlyDictionary<string, string> Metadata,
    IReadOnlyList<ExtractedImage>? Images = null,
    bool RequiresOcr = false,
    int PageOrSheetCount = 1,
    int UnsupportedVisualCount = 0)
{
    public IReadOnlyList<ExtractedImage> ExtractedImages => Images ?? [];
}

public sealed class TextDocumentAdapter : IDocumentAdapter
{
    private static readonly HashSet<string> Extensions = new(StringComparer.OrdinalIgnoreCase)
    {
        ".txt", ".md", ".markdown", ".csv",
    };

    public IReadOnlySet<DocumentFormat> Formats { get; } = new HashSet<DocumentFormat> { DocumentFormat.PlainText, DocumentFormat.Csv };

    public bool CanRead(string path) => Extensions.Contains(Path.GetExtension(path));

    public async Task<ExtractedDocument> ExtractAsync(string path, CancellationToken cancellationToken = default)
    {
        if (!CanRead(path))
        {
            throw new NotSupportedException("This adapter only reads plain text, Markdown, and CSV files.");
        }

        var encoding = await DetectEncodingAsync(path, cancellationToken);
        var content = await File.ReadAllTextAsync(path, encoding, cancellationToken);
        var markdown = Path.GetExtension(path).Equals(".csv", StringComparison.OrdinalIgnoreCase)
            ? $"```csv\n{content}\n```\n"
            : content;
        return new ExtractedDocument(markdown, new Dictionary<string, string>
        {
            ["fileName"] = Path.GetFileName(path),
            ["encoding"] = encoding.WebName,
        });
    }

    private static async Task<Encoding> DetectEncodingAsync(string path, CancellationToken cancellationToken)
    {
        var buffer = new byte[4];
        await using var stream = File.OpenRead(path);
        var read = await stream.ReadAsync(buffer, cancellationToken);
        return read switch
        {
            >= 3 when buffer[0] == 0xEF && buffer[1] == 0xBB && buffer[2] == 0xBF => new UTF8Encoding(true),
            >= 2 when buffer[0] == 0xFF && buffer[1] == 0xFE => Encoding.Unicode,
            >= 2 when buffer[0] == 0xFE && buffer[1] == 0xFF => Encoding.BigEndianUnicode,
            _ => new UTF8Encoding(false, true),
        };
    }
}
