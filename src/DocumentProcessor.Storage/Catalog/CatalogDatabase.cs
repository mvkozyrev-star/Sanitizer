using Microsoft.Data.Sqlite;
using System.Text.Json;
using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Storage.Catalog;

public sealed class CatalogDatabase
{
    public async Task RebuildAsync(string databasePath, CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(databasePath);
        var fullPath = Path.GetFullPath(databasePath);
        Directory.CreateDirectory(Path.GetDirectoryName(fullPath)!);
        var stagingPath = $"{fullPath}.{Guid.NewGuid():N}.tmp";
        try
        {
            var connectionString = new SqliteConnectionStringBuilder
            {
                DataSource = stagingPath,
                Pooling = false,
            }.ToString();
            await using (var connection = new SqliteConnection(connectionString))
            {
                await connection.OpenAsync(cancellationToken);
                var command = connection.CreateCommand();
                command.CommandText = """
                    PRAGMA journal_mode=DELETE;
                    CREATE TABLE documents (
                        document_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        revision TEXT,
                        relative_path TEXT NOT NULL,
                        approval_status TEXT NOT NULL
                    );
                    CREATE VIRTUAL TABLE document_search USING fts5(
                        document_id UNINDEXED,
                        title,
                        content,
                        tags
                    );
                    """;
                await command.ExecuteNonQueryAsync(cancellationToken);
            }

            File.Move(stagingPath, fullPath, overwrite: true);
        }
        finally
        {
            if (File.Exists(stagingPath))
            {
                File.Delete(stagingPath);
            }
        }
    }

    public async Task RebuildProjectAsync(string projectRoot, CancellationToken cancellationToken = default)
    {
        var databasePath = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.sqlite");
        await RebuildAsync(databasePath, cancellationToken);
        var catalogPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.jsonl");
        if (!File.Exists(catalogPath)) return;

        var connectionString = new SqliteConnectionStringBuilder { DataSource = databasePath, Pooling = false }.ToString();
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync(cancellationToken);
        await using var transaction = await connection.BeginTransactionAsync(cancellationToken);
        foreach (var line in await File.ReadAllLinesAsync(catalogPath, cancellationToken))
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var json = JsonDocument.Parse(line);
            var root = json.RootElement;
            var documentId = RequiredString(root, "documentId");
            var title = RequiredString(root, "title");
            var relativePath = RequiredString(root, "markdownPath");
            var approval = RequiredString(root, "approvalStatus");
            var revision = OptionalString(root, "revision");
            var markdownPath = ProjectFileSystem.ResolveInsideRoot(projectRoot, relativePath);
            var content = File.Exists(markdownPath) ? await File.ReadAllTextAsync(markdownPath, cancellationToken) : string.Empty;
            var tags = ExtractTags(content);

            var command = connection.CreateCommand();
            command.Transaction = (SqliteTransaction)transaction;
            command.CommandText = """
                INSERT OR REPLACE INTO documents(document_id, title, revision, relative_path, approval_status)
                VALUES ($id, $title, $revision, $path, $approval);
                INSERT INTO document_search(document_id, title, content, tags)
                VALUES ($id, $title, $content, $tags);
                """;
            command.Parameters.AddWithValue("$id", documentId);
            command.Parameters.AddWithValue("$title", title);
            command.Parameters.AddWithValue("$revision", (object?)revision ?? DBNull.Value);
            command.Parameters.AddWithValue("$path", relativePath);
            command.Parameters.AddWithValue("$approval", approval);
            command.Parameters.AddWithValue("$content", content);
            command.Parameters.AddWithValue("$tags", tags);
            await command.ExecuteNonQueryAsync(cancellationToken);
        }
        await transaction.CommitAsync(cancellationToken);
    }

    public async Task<IReadOnlyList<CatalogSearchResult>> SearchAsync(string projectRoot, string query, CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(query)) return [];
        var databasePath = ProjectFileSystem.ResolveInsideRoot(projectRoot, "index/catalog.sqlite");
        if (!File.Exists(databasePath)) await RebuildProjectAsync(projectRoot, cancellationToken);
        var connectionString = new SqliteConnectionStringBuilder { DataSource = databasePath, Mode = SqliteOpenMode.ReadOnly, Pooling = false }.ToString();
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync(cancellationToken);
        var command = connection.CreateCommand();
        command.CommandText = """
            SELECT d.document_id, d.title, d.revision, d.relative_path,
                   snippet(document_search, 2, '[', ']', ' … ', 12)
            FROM document_search
            JOIN documents d ON d.document_id = document_search.document_id
            WHERE document_search MATCH $query
            ORDER BY rank
            LIMIT 100;
            """;
        command.Parameters.AddWithValue("$query", ToFtsQuery(query));
        var results = new List<CatalogSearchResult>();
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        while (await reader.ReadAsync(cancellationToken))
            results.Add(new CatalogSearchResult(reader.GetString(0), reader.GetString(1), reader.IsDBNull(2) ? null : reader.GetString(2), reader.GetString(3), reader.GetString(4)));
        return results;
    }

    private static string RequiredString(JsonElement element, string name) => element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
        ? value.GetString()! : throw new InvalidDataException($"Catalog record is missing {name}.");
    private static string? OptionalString(JsonElement element, string name) => element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
    private static string ExtractTags(string content) => string.Join(' ', System.Text.RegularExpressions.Regex.Matches(content, @"\b[A-Z]{2,}[A-Z0-9]*[-_]?[A-Z0-9]+\b", System.Text.RegularExpressions.RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1)).Select(match => match.Value).Distinct(StringComparer.Ordinal).Take(500));
    private static string ToFtsQuery(string query) => string.Join(" AND ", query.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Take(20).Select(term => $"\"{term.Replace("\"", "\"\"")}\"*"));
}

public sealed record CatalogSearchResult(string DocumentId, string Title, string? Revision, string RelativePath, string Snippet);
