#if WINDOWS
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text;
using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Documents;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;
using SkiaSharp;
using Windows.Data.Pdf;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage;
using Windows.Storage.Streams;

namespace DocumentProcessor.Infrastructure.Processing;

public sealed class WindowsVisualSanitizationService(
    TextSanitizationEngine sanitizer,
    TextProhibitedTermVerifier verifier) : IVisualSanitizationService
{
    private const long MaxPixels = 100_000_000;
    private readonly OcrEngine? _engine = OcrEngine.TryCreateFromUserProfileLanguages();
    public bool IsAvailable => _engine is not null;

    public async Task<IReadOnlyList<SanitizedVisualPage>> SanitizeAsync(
        string sourcePath,
        DocumentFormat format,
        IReadOnlyList<SanitizationRule> rules,
        CancellationToken cancellationToken = default)
    {
        if (_engine is null) throw new NotSupportedException("Windows OCR is not available for the user's installed languages.");
        var pages = format == DocumentFormat.Pdf
            ? await RenderPdfAsync(sourcePath, cancellationToken)
            : new List<byte[]> { await File.ReadAllBytesAsync(sourcePath, cancellationToken) };
        var results = new List<SanitizedVisualPage>(pages.Count);
        for (var index = 0; index < pages.Count; index++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            results.Add(await SanitizePageAsync(pages[index], index + 1, rules, cancellationToken));
        }
        return results;
    }

    public async Task<ManualVisualRedactionResult> RedactRegionAsync(
        byte[] sanitizedPng,
        double leftFraction,
        double topFraction,
        double widthFraction,
        double heightFraction,
        string? replacement,
        IReadOnlyList<SanitizationRule> rules,
        CancellationToken cancellationToken = default)
    {
        if (_engine is null) throw new NotSupportedException("Windows OCR is not available for the user's installed languages.");
        if (leftFraction < 0 || topFraction < 0 || widthFraction <= 0 || heightFraction <= 0 || leftFraction + widthFraction > 1 || topFraction + heightFraction > 1)
            throw new ArgumentOutOfRangeException(nameof(leftFraction), "The redaction region must stay inside the page.");
        using var bitmap = SKBitmap.Decode(sanitizedPng) ?? throw new InvalidDataException("The sanitized page could not be decoded.");
        var rectangle = new SKRect((float)(bitmap.Width * leftFraction), (float)(bitmap.Height * topFraction), (float)(bitmap.Width * (leftFraction + widthFraction)), (float)(bitmap.Height * (topFraction + heightFraction)));
        using var canvas = new SKCanvas(bitmap);
        using var fill = new SKPaint { Color = SKColors.Black, IsAntialias = false, Style = SKPaintStyle.Fill };
        canvas.DrawRect(rectangle, fill);
        if (!string.IsNullOrWhiteSpace(replacement))
        {
            using var textPaint = new SKPaint { Color = SKColors.White, IsAntialias = true };
            using var font = new SKFont(SKTypeface.Default, Math.Max(8, rectangle.Height * 0.65f));
            canvas.DrawText(replacement.Trim(), rectangle.Left + 2, rectangle.MidY + font.Size * 0.35f, SKTextAlign.Left, font, textPaint);
        }
        using var image = SKImage.FromBitmap(bitmap);
        using var encoded = image.Encode(SKEncodedImageFormat.Png, 100);
        var bytes = encoded.ToArray();
        var finalOcr = await RecognizeAsync(bytes, cancellationToken);
        var verification = verifier.Verify(finalOcr.Text, rules, SanitizationTarget.DocumentContent | SanitizationTarget.DrawingsAndImages);
        return new ManualVisualRedactionResult(bytes, verification.Passed);
    }

    private async Task<SanitizedVisualPage> SanitizePageAsync(byte[] source, int pageNumber, IReadOnlyList<SanitizationRule> rules, CancellationToken token)
    {
        using var bitmap = SKBitmap.Decode(source) ?? throw new InvalidDataException("The image could not be decoded safely.");
        if ((long)bitmap.Width * bitmap.Height > MaxPixels) throw new InvalidDataException("The image is too large to process safely.");
        var recognized = await RecognizeAsync(source, token);
        var mapped = MapWords(recognized);
        var target = SanitizationTarget.DocumentContent | SanitizationTarget.DrawingsAndImages;
        var textResult = sanitizer.Sanitize(mapped.Text, rules, target);
        using var originalImage = SKImage.FromBitmap(bitmap);
        using var originalEncoded = originalImage.Encode(SKEncodedImageFormat.Png, 100);
        var originalPng = originalEncoded.ToArray();
        using var surface = new SKCanvas(bitmap);
        using var fill = new SKPaint { Color = SKColors.Black, IsAntialias = false, Style = SKPaintStyle.Fill };
        using var textPaint = new SKPaint { Color = SKColors.White, IsAntialias = true };
        var applicable = rules.ToDictionary(rule => rule.RuleId);
        foreach (var occurrence in textResult.Occurrences)
        {
            var words = mapped.Words.Where(word => word.Start < occurrence.Start + occurrence.SourceLength && occurrence.Start < word.Start + word.Length).ToArray();
            if (words.Length == 0) continue;
            var rectangle = words.Select(word => word.Rectangle).Aggregate(SKRect.Union);
            rectangle.Inflate(2, 2);
            surface.DrawRect(rectangle, fill);
            if (applicable[occurrence.RuleId].Action == SanitizationAction.Mask && occurrence.Replacement is { Length: > 0 } replacement)
            {
                using var font = new SKFont(SKTypeface.Default, Math.Max(8, rectangle.Height * 0.65f));
                surface.DrawText(replacement, rectangle.Left + 2, rectangle.MidY + font.Size * 0.35f, SKTextAlign.Left, font, textPaint);
            }
        }

        using var image = SKImage.FromBitmap(bitmap);
        using var encoded = image.Encode(SKEncodedImageFormat.Png, 100);
        var sanitizedBytes = encoded.ToArray();
        var finalOcr = await RecognizeAsync(sanitizedBytes, token);
        var verification = verifier.Verify(finalOcr.Text, rules, target);
        var hasVisualRules = rules.Any(rule => rule.IsEnabled && (rule.Targets & target) != 0);
        var passed = verification.Passed && (!hasVisualRules || !string.IsNullOrWhiteSpace(recognized.Text));
        return new SanitizedVisualPage(pageNumber, recognized.Text, finalOcr.Text, originalPng, sanitizedBytes, passed, textResult.Occurrences.Count);
    }

    private async Task<OcrResult> RecognizeAsync(byte[] image, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var random = new InMemoryRandomAccessStream();
        await random.WriteAsync(image.AsBuffer()).AsTask(token);
        random.Seek(0);
        var decoder = await BitmapDecoder.CreateAsync(random).AsTask(token);
        if ((long)decoder.PixelWidth * decoder.PixelHeight > MaxPixels) throw new InvalidDataException("The image is too large to process safely.");
        using var software = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied).AsTask(token);
        return await _engine!.RecognizeAsync(software).AsTask(token);
    }

    private static MappedText MapWords(OcrResult result)
    {
        var builder = new StringBuilder();
        var words = new List<MappedWord>();
        foreach (var line in result.Lines)
        {
            foreach (var word in line.Words)
            {
                if (builder.Length > 0 && builder[^1] != '\n') builder.Append(' ');
                var start = builder.Length;
                builder.Append(word.Text);
                var rect = word.BoundingRect;
                words.Add(new MappedWord(start, word.Text.Length, new SKRect((float)rect.X, (float)rect.Y, (float)rect.Right, (float)rect.Bottom)));
            }
            builder.AppendLine();
        }
        return new MappedText(builder.ToString(), words);
    }

    private static async Task<List<byte[]>> RenderPdfAsync(string path, CancellationToken token)
    {
        var file = await StorageFile.GetFileFromPathAsync(Path.GetFullPath(path)).AsTask(token);
        var document = await PdfDocument.LoadFromFileAsync(file).AsTask(token);
        var pages = new List<byte[]>((int)document.PageCount);
        for (uint index = 0; index < document.PageCount; index++)
        {
            token.ThrowIfCancellationRequested();
            using var page = document.GetPage(index);
            using var output = new InMemoryRandomAccessStream();
            var options = new PdfPageRenderOptions
            {
                DestinationWidth = (uint)Math.Max(1, page.Dimensions.MediaBox.Width * 2),
                DestinationHeight = (uint)Math.Max(1, page.Dimensions.MediaBox.Height * 2),
            };
            if ((long)options.DestinationWidth * options.DestinationHeight > MaxPixels) throw new InvalidDataException("A PDF page is too large to render safely.");
            await page.RenderToStreamAsync(output, options).AsTask(token);
            output.Seek(0);
            using var memory = new MemoryStream();
            await output.AsStreamForRead().CopyToAsync(memory, token);
            pages.Add(memory.ToArray());
        }
        return pages;
    }

    private sealed record MappedText(string Text, IReadOnlyList<MappedWord> Words);
    private sealed record MappedWord(int Start, int Length, SKRect Rectangle);
}
#endif
