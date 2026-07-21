using System.Text.Json;

namespace DocumentProcessor.App;

public sealed record RecentProject(string ProjectPath, string DisplayName, bool IsArchived, DateTimeOffset LastOpenedUtc);

public sealed class RecentProjectStore
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private readonly string _path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DocumentProcessor", "recent-projects.json");

    public async Task<IReadOnlyList<RecentProject>> LoadAsync(CancellationToken cancellationToken = default)
    {
        if (!File.Exists(_path)) return [];
        await using var stream = File.OpenRead(_path);
        return await JsonSerializer.DeserializeAsync<RecentProject[]>(stream, JsonOptions, cancellationToken) ?? [];
    }

    public async Task SaveAsync(IReadOnlyList<RecentProject> projects, CancellationToken cancellationToken = default)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
        var temporary = $"{_path}.{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllTextAsync(temporary, JsonSerializer.Serialize(projects, JsonOptions), cancellationToken);
            File.Move(temporary, _path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }
}
