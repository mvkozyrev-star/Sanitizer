using System.IO.Compression;
using System.Text;
using System.Xml.Linq;

namespace DocumentProcessor.Processing.Documents;

public sealed class OpenXmlDocumentAdapter : IDocumentAdapter
{
    private static readonly XNamespace Word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private static readonly XNamespace Spreadsheet = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private static readonly XNamespace Drawing = "http://schemas.openxmlformats.org/drawingml/2006/main";

    public IReadOnlySet<DocumentFormat> Formats { get; } = new HashSet<DocumentFormat> { DocumentFormat.Docx, DocumentFormat.Xlsx, DocumentFormat.Pptx };

    public async Task<ExtractedDocument> ExtractAsync(string path, CancellationToken cancellationToken = default)
    {
        await using var stream = File.OpenRead(path);
        using var archive = new ZipArchive(stream, ZipArchiveMode.Read);
        var format = archive.GetEntry("word/document.xml") is not null ? DocumentFormat.Docx
            : archive.GetEntry("xl/workbook.xml") is not null ? DocumentFormat.Xlsx
            : archive.GetEntry("ppt/presentation.xml") is not null ? DocumentFormat.Pptx : DocumentFormat.Unknown;
        var metadata = await ExtractMetadataAsync(archive, cancellationToken);
        var mediaEntries = archive.Entries.Count(entry => entry.FullName.Contains("/media/", StringComparison.OrdinalIgnoreCase) && entry.Length > 0);
        var images = await ExtractImagesAsync(archive, cancellationToken);
        var (markdown, count) = format switch
        {
            DocumentFormat.Docx => await ExtractWordAsync(archive, cancellationToken),
            DocumentFormat.Xlsx => await ExtractWorkbookAsync(archive, cancellationToken),
            DocumentFormat.Pptx => await ExtractPresentationAsync(archive, cancellationToken),
            _ => throw new InvalidDataException("The Office package does not contain a supported document structure."),
        };
        return new ExtractedDocument(markdown, metadata, images, mediaEntries > 0, count, mediaEntries - images.Count);
    }

    private static async Task<(string, int)> ExtractWordAsync(ZipArchive archive, CancellationToken token)
    {
        var entries = archive.Entries.Where(entry => entry.FullName.Equals("word/document.xml", StringComparison.OrdinalIgnoreCase) ||
            entry.FullName.StartsWith("word/header", StringComparison.OrdinalIgnoreCase) || entry.FullName.StartsWith("word/footer", StringComparison.OrdinalIgnoreCase) ||
            entry.FullName is "word/footnotes.xml" or "word/endnotes.xml" or "word/comments.xml").ToArray();
        var builder = new StringBuilder();
        foreach (var entry in entries)
        {
            var document = await LoadXmlAsync(entry, token);
            if (entry.FullName != "word/document.xml") builder.AppendLine($"\n## {Path.GetFileNameWithoutExtension(entry.Name)}\n");
            foreach (var paragraph in document.Descendants(Word + "p"))
            {
                var text = string.Concat(paragraph.Descendants().Where(node => node.Name == Word + "t" || node.Name == Word + "tab" || node.Name == Word + "br")
                    .Select(node => node.Name == Word + "tab" ? "\t" : node.Name == Word + "br" ? "\n" : node.Value));
                if (!string.IsNullOrWhiteSpace(text)) builder.AppendLine(text.Trim());
            }
        }
        return (builder.ToString(), 1);
    }

    private static async Task<(string, int)> ExtractWorkbookAsync(ZipArchive archive, CancellationToken token)
    {
        var sharedStrings = new List<string>();
        if (archive.GetEntry("xl/sharedStrings.xml") is { } shared)
        {
            var xml = await LoadXmlAsync(shared, token);
            sharedStrings.AddRange(xml.Descendants(Spreadsheet + "si").Select(item => string.Concat(item.Descendants(Spreadsheet + "t").Select(text => text.Value))));
        }
        var sheets = archive.Entries.Where(entry => entry.FullName.StartsWith("xl/worksheets/sheet", StringComparison.OrdinalIgnoreCase) && entry.FullName.EndsWith(".xml", StringComparison.OrdinalIgnoreCase)).OrderBy(NumericSuffix).ToArray();
        var builder = new StringBuilder();
        for (var index = 0; index < sheets.Length; index++)
        {
            builder.AppendLine($"# Sheet {index + 1}\n");
            var xml = await LoadXmlAsync(sheets[index], token);
            foreach (var row in xml.Descendants(Spreadsheet + "row"))
            {
                var values = row.Elements(Spreadsheet + "c").Select(cell => EscapeTable(ReadCell(cell, sharedStrings)));
                builder.Append('|').Append(string.Join('|', values)).AppendLine("|");
            }
            builder.AppendLine();
        }
        return (builder.ToString(), sheets.Length);
    }

    private static async Task<(string, int)> ExtractPresentationAsync(ZipArchive archive, CancellationToken token)
    {
        var slides = archive.Entries.Where(entry => entry.FullName.StartsWith("ppt/slides/slide", StringComparison.OrdinalIgnoreCase) && entry.FullName.EndsWith(".xml", StringComparison.OrdinalIgnoreCase)).OrderBy(NumericSuffix).ToArray();
        var builder = new StringBuilder();
        for (var index = 0; index < slides.Length; index++)
        {
            builder.AppendLine($"# Slide {index + 1}\n");
            var xml = await LoadXmlAsync(slides[index], token);
            foreach (var paragraph in xml.Descendants(Drawing + "p"))
            {
                var text = string.Concat(paragraph.Descendants(Drawing + "t").Select(value => value.Value));
                if (!string.IsNullOrWhiteSpace(text)) builder.AppendLine(text.Trim());
            }
            var notes = archive.GetEntry($"ppt/notesSlides/notesSlide{index + 1}.xml");
            if (notes is not null)
            {
                var notesXml = await LoadXmlAsync(notes, token);
                var noteText = string.Join('\n', notesXml.Descendants(Drawing + "p").Select(p => string.Concat(p.Descendants(Drawing + "t").Select(t => t.Value))).Where(value => !string.IsNullOrWhiteSpace(value)));
                if (!string.IsNullOrWhiteSpace(noteText)) builder.AppendLine($"\n## Speaker notes\n\n{noteText}");
            }
            builder.AppendLine();
        }
        return (builder.ToString(), slides.Length);
    }

    private static string ReadCell(XElement cell, IReadOnlyList<string> shared)
    {
        var type = (string?)cell.Attribute("t");
        if (type == "inlineStr") return string.Concat(cell.Descendants(Spreadsheet + "t").Select(value => value.Value));
        var value = cell.Element(Spreadsheet + "v")?.Value ?? string.Empty;
        return type == "s" && int.TryParse(value, out var index) && index >= 0 && index < shared.Count ? shared[index] : value;
    }

    private static async Task<Dictionary<string, string>> ExtractMetadataAsync(ZipArchive archive, CancellationToken token)
    {
        var metadata = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in archive.Entries.Where(entry => entry.FullName.StartsWith("docProps/", StringComparison.OrdinalIgnoreCase) && entry.FullName.EndsWith(".xml", StringComparison.OrdinalIgnoreCase)))
        {
            var xml = await LoadXmlAsync(entry, token);
            foreach (var element in xml.Root?.DescendantsAndSelf().Where(element => !element.HasElements && !string.IsNullOrWhiteSpace(element.Value)) ?? [])
                metadata[$"{Path.GetFileNameWithoutExtension(entry.Name)}.{element.Name.LocalName}"] = element.Value.Trim();
        }
        return metadata;
    }

    private static async Task<List<ExtractedImage>> ExtractImagesAsync(ZipArchive archive, CancellationToken token)
    {
        var images = new List<ExtractedImage>();
        foreach (var entry in archive.Entries.Where(entry => entry.FullName.Contains("/media/", StringComparison.OrdinalIgnoreCase) && entry.Length > 0 && IsSupportedImage(entry.Name)))
        {
            await using var input = entry.Open();
            using var output = new MemoryStream();
            await input.CopyToAsync(output, token);
            images.Add(new ExtractedImage(entry.Name, GetMediaType(entry.Name), output.ToArray()));
        }
        return images;
    }

    private static async Task<XDocument> LoadXmlAsync(ZipArchiveEntry entry, CancellationToken token)
    {
        await using var stream = entry.Open();
        return await XDocument.LoadAsync(stream, LoadOptions.None, token);
    }

    private static int NumericSuffix(ZipArchiveEntry entry) => int.TryParse(new string(Path.GetFileNameWithoutExtension(entry.Name).Where(char.IsDigit).ToArray()), out var value) ? value : int.MaxValue;
    private static string EscapeTable(string value) => value.Replace("|", "\\|").Replace("\r", " ").Replace("\n", " ");
    private static string GetMediaType(string name) => Path.GetExtension(name).ToLowerInvariant() switch { ".png" => "image/png", ".jpg" or ".jpeg" => "image/jpeg", ".tif" or ".tiff" => "image/tiff", ".bmp" => "image/bmp", ".webp" => "image/webp", _ => "application/octet-stream" };
    private static bool IsSupportedImage(string name) => Path.GetExtension(name).ToLowerInvariant() is ".png" or ".jpg" or ".jpeg" or ".tif" or ".tiff" or ".bmp" or ".webp";
}
