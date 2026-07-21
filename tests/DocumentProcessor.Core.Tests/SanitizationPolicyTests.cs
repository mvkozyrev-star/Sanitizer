using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Core.Tests;

public sealed class SanitizationPolicyTests
{
    [Fact]
    public void Mask_RequiresLiteralReplacement()
    {
        var rule = SanitizationRule.Create("ABC Manufacturing", SanitizationAction.Mask);

        var issues = new SanitizationPolicyValidator().Validate([rule]);

        Assert.Contains(issues, issue => issue.Code == "missing-replacement" && issue.Severity == PolicyIssueSeverity.Error);
    }

    [Fact]
    public void Delete_DoesNotRequireReplacement()
    {
        var rule = SanitizationRule.Create("Project Apollo", SanitizationAction.Delete);

        var issues = new SanitizationPolicyValidator().Validate([rule]);

        Assert.DoesNotContain(issues, issue => issue.Severity == PolicyIssueSeverity.Error);
    }

    [Fact]
    public void DuplicateAndOverlappingRules_AreWarnedDeterministically()
    {
        var first = SanitizationRule.Create("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]");
        var duplicate = SanitizationRule.Create("abc manufacturing", SanitizationAction.Delete);
        var overlap = SanitizationRule.Create("Manufacturing", SanitizationAction.Delete);

        var issues = new SanitizationPolicyValidator().Validate([first, duplicate, overlap]);

        Assert.Contains(issues, issue => issue.Code == "duplicate-rule");
        Assert.Contains(issues, issue => issue.Code == "overlapping-rule");
    }
}

