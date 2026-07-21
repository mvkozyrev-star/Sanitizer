using System.IO.Compression;

namespace DocumentProcessor.Processing.Documents;

public enum DocumentFormat
{
    Unknown, PlainText, Csv, Pdf, Docx, Xlsx, Pptx, Png, Jpeg, Tiff, Bmp, Webp, Zip,
}

public sealed class DocumentFormatDetector
{
    public async Task<DocumentFormat> DetectAsync(string path, CancellationToken cancellationToken = default)
    {
        var header = new byte[16];
        await using var stream = File.OpenRead(path);
        var read = await stream.ReadAsync(header, cancellationToken);
        if (read >= 5 && header.AsSpan(0, 5).SequenceEqual("%PDF-"u8)) return DocumentFormat.Pdf;
        if (read >= 8 && header.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 })) return DocumentFormat.Png;
        if (read >= 3 && header[0] == 0xFF && header[1] == 0xD8 && header[2] == 0xFF) return DocumentFormat.Jpeg;
        if (read >= 4 && ((header[0] == 0x49 && header[1] == 0x49 && header[2] == 0x2A && header[3] == 0) || (header[0] == 0x4D && header[1] == 0x4D && header[2] == 0 && header[3] == 0x2A))) return DocumentFormat.Tiff;
        if (read >= 2 && header[0] == 0x42 && header[1] == 0x4D) return DocumentFormat.Bmp;
        if (read >= 12 && header.AsSpan(0, 4).SequenceEqual("RIFF"u8) && header.AsSpan(8, 4).SequenceEqual("WEBP"u8)) return DocumentFormat.Webp;
        if (read >= 4 && header[0] == 0x50 && header[1] == 0x4B)
        {
            stream.Position = 0;
            using var archive = new ZipArchive(stream, ZipArchiveMode.Read, leaveOpen: true);
            if (archive.GetEntry("word/document.xml") is not null) return DocumentFormat.Docx;
            if (archive.GetEntry("xl/workbook.xml") is not null) return DocumentFormat.Xlsx;
            if (archive.GetEntry("ppt/presentation.xml") is not null) return DocumentFormat.Pptx;
            return DocumentFormat.Zip;
        }

        if (header.Take(read).Any(value => value == 0)) return DocumentFormat.Unknown;
        var extension = Path.GetExtension(path);
        if (extension.Equals(".csv", StringComparison.OrdinalIgnoreCase)) return DocumentFormat.Csv;
        return extension.Equals(".txt", StringComparison.OrdinalIgnoreCase) || extension.Equals(".md", StringComparison.OrdinalIgnoreCase) || extension.Equals(".markdown", StringComparison.OrdinalIgnoreCase)
            ? DocumentFormat.PlainText : DocumentFormat.Unknown;
    }
}
