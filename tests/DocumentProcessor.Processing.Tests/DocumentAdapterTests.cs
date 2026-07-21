using System.IO.Compression;
using System.Text;
using DocumentProcessor.Processing.Documents;

namespace DocumentProcessor.Processing.Tests;

public sealed class DocumentAdapterTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"document-adapters-{Guid.NewGuid():N}");
    public DocumentAdapterTests() => Directory.CreateDirectory(_root);

    [Fact]
    public async Task DetectsDocxByContentAndExtractsBodyHiddenAreasMetadataAndImages()
    {
        var path = Path.Combine(_root, "misnamed.bin");
        CreatePackage(path,
            ("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>ABC Manufacturing body</w:t></w:r></w:p></w:body></w:document>"),
            ("word/header1.xml", "<w:hdr xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:p><w:r><w:t>Secret header</w:t></w:r></w:p></w:hdr>"),
            ("word/comments.xml", "<w:comments xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:comment><w:p><w:r><w:t>Hidden comment</w:t></w:r></w:p></w:comment></w:comments>"),
            ("docProps/core.xml", "<cp:coreProperties xmlns:cp='urn:core'><cp:creator>Confidential Author</cp:creator></cp:coreProperties>"),
            ("word/media/image1.png", "PNG"));

        Assert.Equal(DocumentFormat.Docx, await new DocumentFormatDetector().DetectAsync(path));
        var result = await new OpenXmlDocumentAdapter().ExtractAsync(path);
        Assert.Contains("ABC Manufacturing body", result.Markdown);
        Assert.Contains("Secret header", result.Markdown);
        Assert.Contains("Hidden comment", result.Markdown);
        Assert.Contains("Confidential Author", result.Metadata.Values);
        Assert.Single(result.ExtractedImages);
    }

    [Fact]
    public async Task ExtractsXlsxSharedStringsAndPptxNotes()
    {
        var xlsx = Path.Combine(_root, "book.xlsx");
        CreatePackage(xlsx,
            ("xl/workbook.xml", "<workbook/>"),
            ("xl/sharedStrings.xml", "<sst xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><si><t>CHWP-1</t></si></sst>"),
            ("xl/worksheets/sheet1.xml", "<worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><sheetData><row><c t='s'><v>0</v></c><c><v>42</v></c></row></sheetData></worksheet>"));
        var pptx = Path.Combine(_root, "slides.pptx");
        CreatePackage(pptx,
            ("ppt/presentation.xml", "<presentation/>"),
            ("ppt/slides/slide1.xml", "<p:sld xmlns:p='urn:p' xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'><a:p><a:r><a:t>Sequence</a:t></a:r></a:p></p:sld>"),
            ("ppt/notesSlides/notesSlide1.xml", "<p:notes xmlns:p='urn:p' xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'><a:p><a:r><a:t>Private note</a:t></a:r></a:p></p:notes>"));

        var adapter = new OpenXmlDocumentAdapter();
        Assert.Contains("|CHWP-1|42|", (await adapter.ExtractAsync(xlsx)).Markdown);
        var slides = (await adapter.ExtractAsync(pptx)).Markdown;
        Assert.Contains("Sequence", slides);
        Assert.Contains("Private note", slides);
    }

    private static void CreatePackage(string path, params (string Name, string Content)[] entries)
    {
        using var archive = ZipFile.Open(path, ZipArchiveMode.Create);
        foreach (var entry in entries)
        {
            using var stream = archive.CreateEntry(entry.Name).Open();
            var bytes = Encoding.UTF8.GetBytes(entry.Content);
            stream.Write(bytes);
        }
    }

    public void Dispose() { if (Directory.Exists(_root)) Directory.Delete(_root, true); }
}
