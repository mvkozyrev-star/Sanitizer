using System.Text.Json.Serialization;

namespace DocumentProcessor.Core.Projects;

public sealed record ProjectManifest
{
    public const int CurrentSchemaVersion = 1;

    public required Guid ProjectId { get; init; }
    public required string Name { get; init; }
    public int SchemaVersion { get; init; } = CurrentSchemaVersion;
    public DateTimeOffset CreatedUtc { get; init; }
    public DateTimeOffset UpdatedUtc { get; init; }
    public bool IsArchived { get; init; }
    public IReadOnlyList<ProjectCategory> Categories { get; init; } = ProjectCategory.Defaults;

    [JsonIgnore]
    public string DisplayName => Name.Trim();

    public static ProjectManifest Create(string name, TimeProvider? timeProvider = null)
    {
        var normalizedName = ProjectName.Validate(name);
        var now = (timeProvider ?? TimeProvider.System).GetUtcNow();
        return new ProjectManifest
        {
            ProjectId = Guid.NewGuid(),
            Name = normalizedName,
            CreatedUtc = now,
            UpdatedUtc = now,
        };
    }
}

public sealed record ProjectCategory(string Id, string DisplayName)
{
    public static IReadOnlyList<ProjectCategory> Defaults { get; } =
    [
        new("inbox", "Inbox"),
        new("specifications", "Specifications"),
        new("control-narratives", "Control Narratives"),
        new("sequences", "Sequences of Operation"),
        new("mechanical-drawings", "Mechanical Drawings"),
        new("electrical-drawings", "Electrical Drawings"),
        new("pids", "P&IDs"),
        new("architectural-drawings", "Architectural and Building Drawings"),
        new("other", "Other Documents"),
        new("requires-review", "Requires Review"),
        new("approved", "Approved for AI"),
    ];
}

