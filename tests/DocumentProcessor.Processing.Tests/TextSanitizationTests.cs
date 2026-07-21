using DocumentProcessor.Core.Sanitization;
using DocumentProcessor.Processing.Sanitization;
using DocumentProcessor.Processing.Verification;

namespace DocumentProcessor.Processing.Tests;

public sealed class TextSanitizationTests
{
    private readonly TextSanitizationEngine _engine = new();
    private readonly TextProhibitedTermVerifier _verifier = new();

    [Fact]
    public void Mask_ReplacesEveryCaseInsensitivePhraseWithLiteralText()
    {
        var rule = Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]");

        var result = _engine.Sanitize("ABC Manufacturing and abc manufacturing", [rule]);

        Assert.Equal("[CUSTOMER] and [CUSTOMER]", result.Content);
        Assert.Equal(2, result.Occurrences.Count);
        Assert.True(_verifier.Verify(result.Content, [rule]).Passed);
    }

    [Fact]
    public void Delete_RemovesPhrase()
    {
        var rule = Rule("Project Apollo", SanitizationAction.Delete);

        var result = _engine.Sanitize("Archive Project Apollo immediately.", [rule]);

        Assert.Equal("Archive  immediately.", result.Content);
    }

    [Fact]
    public void WholeWord_UsesUnicodeLetterBoundaries()
    {
        var rule = Rule("Ångström", SanitizationAction.Mask, "[UNIT]") with { WholeWord = true };

        var result = _engine.Sanitize("Ångström Ångströms XÅngström", [rule]);

        Assert.Equal("[UNIT] Ångströms XÅngström", result.Content);
    }

    [Fact]
    public void CaseSensitiveRule_DoesNotMatchDifferentCase()
    {
        var rule = Rule("Apollo", SanitizationAction.Delete) with { MatchCase = true };

        Assert.Equal("apollo", _engine.Sanitize("apollo", [rule]).Content);
    }

    [Fact]
    public void LongestOverlapWinsRegardlessOfRuleOrder()
    {
        var shortRule = Rule("ABC", SanitizationAction.Delete) with { Precedence = 0 };
        var longRule = Rule("ABC Manufacturing", SanitizationAction.Mask, "[CUSTOMER]") with { Precedence = 1 };

        var result = _engine.Sanitize("ABC Manufacturing", [shortRule, longRule]);

        Assert.Equal("[CUSTOMER]", result.Content);
        Assert.Single(result.Occurrences);
        Assert.Equal(longRule.RuleId, result.Occurrences[0].RuleId);
    }

    [Fact]
    public void Replacement_IsNotRecursivelySanitized()
    {
        var customer = Rule("ABC Manufacturing", SanitizationAction.Mask, "Project Apollo");
        var project = Rule("Project Apollo", SanitizationAction.Delete);

        var result = _engine.Sanitize("ABC Manufacturing", [customer, project]);

        Assert.Equal("Project Apollo", result.Content);
        var verification = _verifier.Verify(result.Content, [customer, project]);
        Assert.False(verification.Passed);
        Assert.Contains(verification.Findings, finding => finding.RuleId == project.RuleId);
    }

    [Fact]
    public void MatchVariations_CoversPluralAndPossessiveForms()
    {
        var rule = Rule("Apollo", SanitizationAction.Mask, "[PROJECT]") with { MatchVariations = true };

        var result = _engine.Sanitize("Apollo Apollo's Apollos", [rule]);

        Assert.Equal("[PROJECT] [PROJECT] [PROJECT]", result.Content);
    }

    [Fact]
    public void PunctuationPhrase_IsMatchedLiterally()
    {
        var rule = Rule("A.B+C", SanitizationAction.Mask, "[CODE]") with { WholeWord = false };

        Assert.Equal("[CODE]", _engine.Sanitize("A.B+C", [rule]).Content);
    }

    [Fact]
    public void ExplicitlySafeOccurrence_IsRestoredWithoutAllowingOtherFindings()
    {
        var rule = Rule("Apollo", SanitizationAction.Mask, "[PROJECT]");
        var exclusion = new SanitizationExclusion(rule.RuleId, 0);

        var result = _engine.Sanitize("Apollo and Apollo", [rule], exclusions: new HashSet<SanitizationExclusion> { exclusion });

        Assert.Equal("Apollo and [PROJECT]", result.Content);
        var preserved = Assert.Single(result.PreservedOccurrences);
        Assert.True(_verifier.Verify(result.Content, [rule], explicitlySafeOccurrences: [preserved]).Passed);
        Assert.False(_verifier.Verify(result.Content, [rule]).Passed);
    }

    private static SanitizationRule Rule(string find, SanitizationAction action, string? replacement = null) => new()
    {
        RuleId = Guid.NewGuid(),
        Find = find,
        Action = action,
        Replacement = replacement,
        Targets = SanitizationTarget.DocumentContent,
        Scope = SanitizationScope.Submission,
        WholeWord = true,
    };
}
