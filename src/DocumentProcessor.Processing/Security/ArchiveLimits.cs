namespace DocumentProcessor.Processing.Security;

public sealed record ArchiveLimits
{
    public int MaximumEntries { get; init; } = 10_000;
    public long MaximumExpandedBytes { get; init; } = 5L * 1024 * 1024 * 1024;
    public long MaximumSingleEntryBytes { get; init; } = 1024L * 1024 * 1024;
    public int MaximumNestingDepth { get; init; } = 3;
    public int MaximumCompressionRatio { get; init; } = 200;
}

public static class ArchiveEntryPath
{
    private static readonly HashSet<string> ReservedNames = new(StringComparer.OrdinalIgnoreCase)
    {
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    };

    public static string Validate(string extractionRoot, string entryName)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(extractionRoot);
        ArgumentException.ThrowIfNullOrWhiteSpace(entryName);
        var normalizedEntry = entryName.Replace(Path.AltDirectorySeparatorChar, Path.DirectorySeparatorChar);
        var segments = normalizedEntry.Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
        if (segments.Length == 0 || Path.IsPathRooted(normalizedEntry))
        {
            throw new InvalidDataException("The archive contains an unsafe path.");
        }

        foreach (var segment in segments)
        {
            if (segment is "." or ".." || segment.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                segment.EndsWith('.') || segment.EndsWith(' ') || ReservedNames.Contains(segment.Split('.')[0]))
            {
                throw new InvalidDataException("The archive contains a filename Windows cannot safely create.");
            }
        }

        var root = Path.GetFullPath(extractionRoot).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var candidate = Path.GetFullPath(Path.Combine(root, normalizedEntry));
        if (!candidate.StartsWith(root, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidDataException("The archive contains an unsafe path.");
        }

        if (candidate.Length > 32_000)
        {
            throw new InvalidDataException("The archive contains a path that is too long.");
        }

        return candidate;
    }
}
