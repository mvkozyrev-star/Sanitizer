namespace DocumentProcessor.Core.Projects;

public static class ProjectName
{
    private static readonly char[] InvalidCharacters = Path.GetInvalidFileNameChars();
    private static readonly HashSet<string> ReservedNames = new(StringComparer.OrdinalIgnoreCase)
    {
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5",
        "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5",
        "LPT6", "LPT7", "LPT8", "LPT9",
    };

    public static string Validate(string name)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        var normalized = name.Trim();
        if (normalized.Length > 120)
        {
            throw new ArgumentException("Project names must be 120 characters or fewer.", nameof(name));
        }

        if (normalized.EndsWith('.') || normalized.Any(character => InvalidCharacters.Contains(character)))
        {
            throw new ArgumentException("The project name contains characters Windows cannot use in a folder name.", nameof(name));
        }

        var stem = normalized.Split('.')[0];
        if (ReservedNames.Contains(stem))
        {
            throw new ArgumentException("The project name is reserved by Windows.", nameof(name));
        }

        return normalized;
    }
}

