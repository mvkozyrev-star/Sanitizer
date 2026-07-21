namespace DocumentProcessor.Core.Sanitization;

public sealed class SanitizationPolicyValidator
{
    public IReadOnlyList<PolicyValidationIssue> Validate(IReadOnlyList<SanitizationRule> rules)
    {
        ArgumentNullException.ThrowIfNull(rules);
        var issues = new List<PolicyValidationIssue>();
        foreach (var rule in rules)
        {
            if (string.IsNullOrWhiteSpace(rule.Find))
            {
                issues.Add(new(PolicyIssueSeverity.Error, "blank-find", "Enter a word or phrase to find.", rule.RuleId));
            }

            if (rule.Action == SanitizationAction.Mask && string.IsNullOrEmpty(rule.Replacement))
            {
                issues.Add(new(PolicyIssueSeverity.Error, "missing-replacement", "Mask rules require literal replacement text.", rule.RuleId));
            }

            if (rule.Targets == SanitizationTarget.None)
            {
                issues.Add(new(PolicyIssueSeverity.Error, "missing-target", "Choose at least one place to sanitize.", rule.RuleId));
            }

            if (rule.Scope == SanitizationScope.CurrentFile && string.IsNullOrWhiteSpace(rule.CurrentFilePath))
            {
                issues.Add(new(PolicyIssueSeverity.Error, "missing-current-file", "Current file scope requires one selected file.", rule.RuleId));
            }

            if (!string.IsNullOrWhiteSpace(rule.Find) && rule.Find.Trim().Length < 3)
            {
                issues.Add(new(PolicyIssueSeverity.Warning, "broad-rule", "Very short rules may remove unrelated content. Review this rule carefully.", rule.RuleId));
            }

            if (rule.Action == SanitizationAction.Mask && string.Equals(rule.Find, rule.Replacement, StringComparison.Ordinal))
            {
                issues.Add(new(PolicyIssueSeverity.Error, "unchanged-mask", "The replacement must differ from the source phrase.", rule.RuleId));
            }
        }

        foreach (var duplicateGroup in rules.Where(rule => rule.IsEnabled && !string.IsNullOrWhiteSpace(rule.Find))
                     .GroupBy(rule => (rule.Find.Trim().ToUpperInvariant(), rule.MatchCase, rule.WholeWord, rule.Scope, rule.Targets))
                     .Where(group => group.Count() > 1))
        {
            foreach (var rule in duplicateGroup)
            {
                issues.Add(new(PolicyIssueSeverity.Warning, "duplicate-rule", "Another enabled rule searches for the same phrase in the same scope and targets.", rule.RuleId));
            }
        }

        var enabled = rules.Where(rule => rule.IsEnabled && !string.IsNullOrWhiteSpace(rule.Find)).ToArray();
        for (var leftIndex = 0; leftIndex < enabled.Length; leftIndex++)
        {
            for (var rightIndex = leftIndex + 1; rightIndex < enabled.Length; rightIndex++)
            {
                var left = enabled[leftIndex];
                var right = enabled[rightIndex];
                if ((left.Targets & right.Targets) == 0 || left.Scope != right.Scope)
                {
                    continue;
                }

                if (left.Find.Contains(right.Find, StringComparison.OrdinalIgnoreCase) || right.Find.Contains(left.Find, StringComparison.OrdinalIgnoreCase))
                {
                    issues.Add(new(PolicyIssueSeverity.Warning, "overlapping-rule", "This phrase overlaps another rule. The longest match will be applied first.", right.RuleId));
                }
            }
        }

        return issues;
    }
}
