using System.Text;
using System.Text.Json;
using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.App;

public sealed class PolicyFileService
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    public async Task ExportAsync(string path, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken = default)
    {
        if (Path.GetExtension(path).Equals(".csv", StringComparison.OrdinalIgnoreCase))
        {
            var lines = new List<string> { "find,action,replacement,matchCase,wholeWord,matchVariations,scope,targets,enabled,precedence" };
            lines.AddRange(rules.Select(rule => string.Join(',',
                Csv(rule.Find), Csv(rule.Action.ToString()), Csv(rule.Replacement ?? string.Empty), rule.MatchCase, rule.WholeWord,
                rule.MatchVariations, Csv(rule.Scope.ToString()), (int)rule.Targets, rule.IsEnabled, rule.Precedence)));
            await File.WriteAllLinesAsync(path, lines, new UTF8Encoding(false), cancellationToken);
            return;
        }
        await File.WriteAllTextAsync(path, JsonSerializer.Serialize(rules, JsonOptions), cancellationToken);
    }

    public async Task<IReadOnlyList<SanitizationRule>> ImportAsync(string path, CancellationToken cancellationToken = default)
    {
        SanitizationRule[] rules;
        if (Path.GetExtension(path).Equals(".csv", StringComparison.OrdinalIgnoreCase))
        {
            var lines = await File.ReadAllLinesAsync(path, cancellationToken);
            rules = lines.Skip(1).Where(line => !string.IsNullOrWhiteSpace(line)).Select((line, index) => ParseCsvRule(line, index)).ToArray();
        }
        else
        {
            await using var stream = File.OpenRead(path);
            rules = await JsonSerializer.DeserializeAsync<SanitizationRule[]>(stream, JsonOptions, cancellationToken)
                ?? throw new InvalidDataException("The policy file is empty or invalid.");
        }
        var errors = new SanitizationPolicyValidator().Validate(rules).Where(issue => issue.Severity == PolicyIssueSeverity.Error).ToArray();
        if (errors.Length > 0) throw new InvalidDataException(errors[0].Message);
        return rules;
    }

    private static SanitizationRule ParseCsvRule(string line, int index)
    {
        var values = ParseCsv(line);
        if (values.Count < 10 || !Enum.TryParse<SanitizationAction>(values[1], true, out var action) ||
            !bool.TryParse(values[3], out var matchCase) || !bool.TryParse(values[4], out var wholeWord) ||
            !bool.TryParse(values[5], out var variations) || !Enum.TryParse<SanitizationScope>(values[6], true, out var scope) ||
            !int.TryParse(values[7], out var targets) || !bool.TryParse(values[8], out var enabled) || !int.TryParse(values[9], out var precedence))
            throw new InvalidDataException($"Policy CSV row {index + 2} is invalid.");
        return new SanitizationRule
        {
            RuleId = Guid.NewGuid(),
            Find = values[0],
            Action = action,
            Replacement = action == SanitizationAction.Mask ? values[2] : null,
            MatchCase = matchCase,
            WholeWord = wholeWord,
            MatchVariations = variations,
            Scope = scope == SanitizationScope.CurrentFile ? SanitizationScope.Submission : scope,
            Targets = (SanitizationTarget)targets,
            IsEnabled = enabled,
            Precedence = precedence
        };
    }

    private static IReadOnlyList<string> ParseCsv(string line)
    {
        var values = new List<string>(); var builder = new StringBuilder(); var quoted = false;
        for (var index = 0; index < line.Length; index++)
        {
            var character = line[index];
            if (character == '"' && quoted && index + 1 < line.Length && line[index + 1] == '"') { builder.Append('"'); index++; }
            else if (character == '"') quoted = !quoted;
            else if (character == ',' && !quoted) { values.Add(builder.ToString()); builder.Clear(); }
            else builder.Append(character);
        }
        if (quoted) throw new InvalidDataException("The policy CSV contains an unterminated quoted value.");
        values.Add(builder.ToString()); return values;
    }

    private static string Csv(string value) => value.IndexOfAny([',', '"', '\r', '\n']) >= 0 ? $"\"{value.Replace("\"", "\"\"")}\"" : value;
}
