namespace DocumentProcessor.Processing.Discovery;

public sealed record DiscoveredFile(string FullPath, string RelativePath, long Length, string Extension, bool IsTemporary);

public sealed record DiscoverySummary(
    IReadOnlyList<DiscoveredFile> Files,
    int TemporaryFileCount,
    int UnsupportedFileCount,
    long TotalBytes);

public sealed class FileDiscoveryService
{
    private static readonly HashSet<string> InitiallyRecognizedExtensions = new(StringComparer.OrdinalIgnoreCase)
    {
        ".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".markdown", ".csv",
        ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".zip",
    };

    public Task<DiscoverySummary> DiscoverAsync(string sourcePath, bool includeSubfolders, CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(sourcePath);
        var fullSourcePath = Path.GetFullPath(sourcePath);
        var files = new List<DiscoveredFile>();

        if (File.Exists(fullSourcePath))
        {
            AddFile(files, fullSourcePath, Path.GetDirectoryName(fullSourcePath)!);
        }
        else if (Directory.Exists(fullSourcePath))
        {
            DiscoverDirectory(files, fullSourcePath, fullSourcePath, includeSubfolders, cancellationToken);
        }
        else
        {
            throw new FileNotFoundException("The selected file or folder is no longer available.", fullSourcePath);
        }

        var result = new DiscoverySummary(
            files,
            files.Count(file => file.IsTemporary),
            files.Count(file => !file.IsTemporary && !InitiallyRecognizedExtensions.Contains(file.Extension)),
            files.Where(file => !file.IsTemporary).Sum(file => file.Length));
        return Task.FromResult(result);
    }

    private static void DiscoverDirectory(
        ICollection<DiscoveredFile> output,
        string directory,
        string root,
        bool recurse,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        foreach (var file in Directory.EnumerateFiles(directory))
        {
            cancellationToken.ThrowIfCancellationRequested();
            AddFile(output, file, root);
        }

        if (!recurse)
        {
            return;
        }

        foreach (var child in Directory.EnumerateDirectories(directory))
        {
            var attributes = File.GetAttributes(child);
            if ((attributes & FileAttributes.ReparsePoint) == 0)
            {
                DiscoverDirectory(output, child, root, recurse: true, cancellationToken);
            }
        }
    }

    private static void AddFile(ICollection<DiscoveredFile> output, string path, string root)
    {
        var info = new FileInfo(path);
        output.Add(new DiscoveredFile(
            info.FullName,
            Path.GetRelativePath(root, info.FullName),
            info.Length,
            info.Extension,
            IsTemporary(info.Name)));
    }

    private static bool IsTemporary(string fileName) =>
        fileName.StartsWith("~$", StringComparison.Ordinal) ||
        fileName.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase) ||
        fileName.EndsWith(".temp", StringComparison.OrdinalIgnoreCase) ||
        fileName.EndsWith(".partial", StringComparison.OrdinalIgnoreCase);
}

