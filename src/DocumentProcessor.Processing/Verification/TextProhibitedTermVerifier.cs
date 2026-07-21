using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Sanitization;

namespace DocumentProcessor.Processing.Verification;

public sealed record VerificationFinding(Guid RuleId, int Start, int Length);

public sealed record VerificationResult(bool Passed, IReadOnlyList<VerificationFinding> Findings);

public sealed class TextProhibitedTermVerifier
{
    public VerificationResult Verify(
        string generatedContent,
        IReadOnlyList<SanitizationRule> rules,
        SanitizationTarget target = SanitizationTarget.DocumentContent,
        IReadOnlyList<PreservedOccurrence>? explicitlySafeOccurrences = null)
    {
        ArgumentNullException.ThrowIfNull(generatedContent);
        ArgumentNullException.ThrowIfNull(rules);
        var findings = rules
            .Where(rule => rule.IsEnabled && (rule.Targets & target) != 0)
            .SelectMany(rule => RulePatternBuilder.Create(rule).Matches(generatedContent)
                .Where(match => explicitlySafeOccurrences?.Any(safe =>
                    safe.RuleId == rule.RuleId && safe.OutputStart == match.Index && safe.Length == match.Length) != true)
                .Select(match => new VerificationFinding(rule.RuleId, match.Index, match.Length)))
            .OrderBy(finding => finding.Start)
            .ThenByDescending(finding => finding.Length)
            .ToArray();
        return new VerificationResult(findings.Length == 0, findings);
    }
}
