using System.IO.Compression;

namespace DocumentProcessor.Processing.Security;

public sealed record ArchiveExtractionResult(
    IReadOnlyList<string> ExtractedFiles,
    int EntryCount,
    long ExpandedBytes);

public sealed class SecureZipExtractor
{
    public async Task<ArchiveExtractionResult> ExtractAsync(
        string archivePath,
        string destinationRoot,
        ArchiveLimits? limits = null,
        CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(archivePath);
        ArgumentException.ThrowIfNullOrWhiteSpace(destinationRoot);
        limits ??= new ArchiveLimits();
        ValidateLimits(limits);
        var archiveFullPath = Path.GetFullPath(archivePath);
        if (!File.Exists(archiveFullPath))
        {
            throw new FileNotFoundException("The selected ZIP archive is no longer available.", archiveFullPath);
        }

        await ValidateZipSignatureAsync(archiveFullPath, cancellationToken);
        var destination = Path.GetFullPath(destinationRoot);
        if (Directory.Exists(destination) || File.Exists(destination))
        {
            throw new IOException("The archive destination already exists.");
        }

        var parent = Path.GetDirectoryName(destination) ?? throw new InvalidOperationException("An archive destination directory is required.");
        Directory.CreateDirectory(parent);
        var staging = Path.Combine(parent, $".{Path.GetFileName(destination)}.{Guid.NewGuid():N}.partial");
        Directory.CreateDirectory(staging);
        var state = new ExtractionState(limits, staging);
        try
        {
            await ExtractArchiveAsync(archiveFullPath, staging, depth: 0, state, cancellationToken);
            Directory.Move(staging, destination);
            return new ArchiveExtractionResult(
                state.ExtractedFiles.Select(path => Path.Combine(destination, Path.GetRelativePath(staging, path))).ToArray(),
                state.EntryCount,
                state.ActualExpandedBytes);
        }
        catch
        {
            if (Directory.Exists(staging))
            {
                Directory.Delete(staging, recursive: true);
            }

            throw;
        }
    }

    private static async Task ExtractArchiveAsync(
        string archivePath,
        string extractionRoot,
        int depth,
        ExtractionState state,
        CancellationToken cancellationToken)
    {
        if (depth > state.Limits.MaximumNestingDepth)
        {
            throw new InvalidDataException("The ZIP archive is nested too deeply.");
        }

        await using var file = new FileStream(archivePath, FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 128, useAsync: true);
        using var archive = new ZipArchive(file, ZipArchiveMode.Read, leaveOpen: false);
        foreach (var entry in archive.Entries)
        {
            cancellationToken.ThrowIfCancellationRequested();
            state.EntryCount++;
            if (state.EntryCount > state.Limits.MaximumEntries)
            {
                throw new InvalidDataException("The ZIP archive contains too many entries.");
            }

            RejectLink(entry);
            if (entry.Length > state.Limits.MaximumSingleEntryBytes)
            {
                throw new InvalidDataException("A ZIP entry is larger than the allowed single-file limit.");
            }

            if (entry.Length > 0 && (entry.CompressedLength == 0 || entry.Length / (double)entry.CompressedLength > state.Limits.MaximumCompressionRatio))
            {
                throw new InvalidDataException("A ZIP entry has an unsafe compression ratio.");
            }

            state.DeclaredExpandedBytes = checked(state.DeclaredExpandedBytes + entry.Length);
            if (state.DeclaredExpandedBytes > state.Limits.MaximumExpandedBytes)
            {
                throw new InvalidDataException("The ZIP archive expands beyond the allowed size.");
            }

            var destination = ArchiveEntryPath.Validate(extractionRoot, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
            if (entry.FullName.EndsWith("/", StringComparison.Ordinal) || entry.FullName.EndsWith("\\", StringComparison.Ordinal))
            {
                Directory.CreateDirectory(destination);
                continue;
            }

            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            if (File.Exists(destination))
            {
                throw new InvalidDataException("The ZIP archive contains colliding file paths.");
            }

            await using (var input = entry.Open())
            await using (var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None, 1024 * 128, useAsync: true))
            {
                var buffer = new byte[1024 * 128];
                while (true)
                {
                    var read = await input.ReadAsync(buffer, cancellationToken);
                    if (read == 0)
                    {
                        break;
                    }

                    state.ActualExpandedBytes = checked(state.ActualExpandedBytes + read);
                    if (state.ActualExpandedBytes > state.Limits.MaximumExpandedBytes)
                    {
                        throw new InvalidDataException("The ZIP archive expands beyond the allowed size.");
                    }

                    await output.WriteAsync(buffer.AsMemory(0, read), cancellationToken);
                }
            }

            if (Path.GetExtension(destination).Equals(".zip", StringComparison.OrdinalIgnoreCase))
            {
                if (depth >= state.Limits.MaximumNestingDepth)
                {
                    throw new InvalidDataException("The ZIP archive is nested too deeply.");
                }

                await ValidateZipSignatureAsync(destination, cancellationToken);
                var nestedRoot = $"{destination}.contents";
                Directory.CreateDirectory(nestedRoot);
                await ExtractArchiveAsync(destination, nestedRoot, depth + 1, state, cancellationToken);
                File.Delete(destination);
            }
            else
            {
                state.ExtractedFiles.Add(destination);
            }
        }
    }

    private static void RejectLink(ZipArchiveEntry entry)
    {
        var unixFileType = (entry.ExternalAttributes >> 16) & 0xF000;
        var windowsAttributes = (FileAttributes)(entry.ExternalAttributes & 0xFFFF);
        if (unixFileType == 0xA000 || windowsAttributes.HasFlag(FileAttributes.ReparsePoint))
        {
            throw new InvalidDataException("The ZIP archive contains a symbolic link or reparse point.");
        }
    }

    private static async Task ValidateZipSignatureAsync(string path, CancellationToken cancellationToken)
    {
        var signature = new byte[4];
        await using var stream = File.OpenRead(path);
        var read = await stream.ReadAsync(signature, cancellationToken);
        var valid = read == 4 && signature[0] == 0x50 && signature[1] == 0x4B &&
            ((signature[2] == 0x03 && signature[3] == 0x04) ||
             (signature[2] == 0x05 && signature[3] == 0x06) ||
             (signature[2] == 0x07 && signature[3] == 0x08));
        if (!valid)
        {
            throw new InvalidDataException("The selected file is not a valid ZIP archive.");
        }
    }

    private static void ValidateLimits(ArchiveLimits limits)
    {
        if (limits.MaximumEntries <= 0 || limits.MaximumExpandedBytes <= 0 || limits.MaximumSingleEntryBytes <= 0 ||
            limits.MaximumNestingDepth < 0 || limits.MaximumCompressionRatio <= 0)
        {
            throw new ArgumentOutOfRangeException(nameof(limits), "Archive limits must be positive.");
        }
    }

    private sealed class ExtractionState(ArchiveLimits limits, string stagingRoot)
    {
        public ArchiveLimits Limits { get; } = limits;
        public string StagingRoot { get; } = stagingRoot;
        public List<string> ExtractedFiles { get; } = [];
        public int EntryCount { get; set; }
        public long DeclaredExpandedBytes { get; set; }
        public long ActualExpandedBytes { get; set; }
    }
}
