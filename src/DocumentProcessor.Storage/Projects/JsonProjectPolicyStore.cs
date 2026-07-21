using System.Text.Json;
using DocumentProcessor.Application.Abstractions;
using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Storage.Projects;

public sealed class JsonProjectPolicyStore(AtomicFileWriter writer) : IProjectPolicyRepository
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    public async Task<IReadOnlyList<SanitizationRule>> LoadAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var path = ProjectFileSystem.ResolveInsideRoot(projectRoot, "sanitization-policy.json");
        if (!File.Exists(path))
        {
            return [];
        }

        await using var stream = File.OpenRead(path);
        return await JsonSerializer.DeserializeAsync<SanitizationRule[]>(stream, JsonOptions, cancellationToken) ?? [];
    }

    public Task SaveAsync(string projectRoot, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken = default) =>
        writer.WriteAllTextAsync(
            ProjectFileSystem.ResolveInsideRoot(projectRoot, "sanitization-policy.json"),
            JsonSerializer.Serialize(rules, JsonOptions),
            cancellationToken);
}

