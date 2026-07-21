using System.Text;
using System.Text.RegularExpressions;
using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Processing.Sanitization;

public sealed record SanitizationOccurrence(
    Guid RuleId,
    int Start,
    int SourceLength,
    SanitizationAction Action,
    string? Replacement);

public sealed record SanitizationExclusion(Guid RuleId, int SourceStart);

public sealed record PreservedOccurrence(Guid RuleId, int SourceStart, int OutputStart, int Length);

public sealed record TextSanitizationResult(
    string Content,
    IReadOnlyList<SanitizationOccurrence> Occurrences,
    IReadOnlyList<PreservedOccurrence> PreservedOccurrences);

public sealed class TextSanitizationEngine
{
    public TextSanitizationResult Sanitize(
        string content,
        IReadOnlyList<SanitizationRule> rules,
        SanitizationTarget target = SanitizationTarget.DocumentContent,
        IReadOnlySet<SanitizationExclusion>? exclusions = null)
    {
        ArgumentNullException.ThrowIfNull(content);
        ArgumentNullException.ThrowIfNull(rules);

        var validationIssues = new SanitizationPolicyValidator().Validate(rules);
        var error = validationIssues.FirstOrDefault(issue => issue.Severity == PolicyIssueSeverity.Error);
        if (error is not null)
        {
            throw new ArgumentException(error.Message, nameof(rules));
        }

        var candidates = rules
            .Where(rule => rule.IsEnabled && (rule.Targets & target) != 0)
            .SelectMany(rule => RulePatternBuilder.Create(rule).Matches(content)
                .Select(match => new Candidate(rule, match.Index, match.Length)))
            .OrderByDescending(candidate => candidate.Length)
            .ThenBy(candidate => candidate.Rule.Precedence)
            .ThenBy(candidate => candidate.Start)
            .ThenBy(candidate => candidate.Rule.RuleId)
            .ToArray();

        var selected = new List<Candidate>();
        foreach (var candidate in candidates)
        {
            if (selected.All(existing => !Overlaps(existing, candidate)))
            {
                selected.Add(candidate);
            }
        }

        selected.Sort((left, right) => left.Start.CompareTo(right.Start));
        var output = new StringBuilder(content.Length);
        var occurrences = new List<SanitizationOccurrence>(selected.Count);
        var preserved = new List<PreservedOccurrence>();
        var position = 0;
        foreach (var candidate in selected)
        {
            output.Append(content, position, candidate.Start - position);
            if (exclusions?.Contains(new SanitizationExclusion(candidate.Rule.RuleId, candidate.Start)) == true)
            {
                var outputStart = output.Length;
                output.Append(content, candidate.Start, candidate.Length);
                preserved.Add(new PreservedOccurrence(candidate.Rule.RuleId, candidate.Start, outputStart, candidate.Length));
                position = candidate.Start + candidate.Length;
                continue;
            }

            var replacement = candidate.Rule.Action == SanitizationAction.Mask ? candidate.Rule.Replacement : null;
            output.Append(replacement);
            occurrences.Add(new SanitizationOccurrence(
                candidate.Rule.RuleId,
                candidate.Start,
                candidate.Length,
                candidate.Rule.Action,
                replacement));
            position = candidate.Start + candidate.Length;
        }

        output.Append(content, position, content.Length - position);
        return new TextSanitizationResult(output.ToString(), occurrences, preserved);
    }

    private static bool Overlaps(Candidate left, Candidate right) =>
        left.Start < right.Start + right.Length && right.Start < left.Start + left.Length;

    private sealed record Candidate(SanitizationRule Rule, int Start, int Length);
}

internal static class RulePatternBuilder
{
    private static readonly TimeSpan MatchTimeout = TimeSpan.FromSeconds(2);

    public static Regex Create(SanitizationRule rule)
    {
        var source = rule.Find.Trim();
        var variants = new HashSet<string>(StringComparer.Ordinal) { source };
        if (rule.MatchVariations && source.Length > 0 && char.IsLetterOrDigit(source[^1]))
        {
            variants.Add($"{source}'s");
            variants.Add($"{source}’s");
            if (!source.EndsWith("s", StringComparison.OrdinalIgnoreCase))
            {
                variants.Add($"{source}s");
            }
        }

        var expression = string.Join('|', variants.OrderByDescending(value => value.Length).Select(Regex.Escape));
        if (rule.WholeWord)
        {
            expression = $@"(?<![\p{{L}}\p{{N}}_])(?:{expression})(?![\p{{L}}\p{{N}}_])";
        }

        var options = RegexOptions.CultureInvariant;
        if (!rule.MatchCase)
        {
            options |= RegexOptions.IgnoreCase;
        }

        return new Regex(expression, options, MatchTimeout);
    }
}
