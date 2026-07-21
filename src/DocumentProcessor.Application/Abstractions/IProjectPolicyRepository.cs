using DocumentProcessor.Core.Sanitization;

namespace DocumentProcessor.Application.Abstractions;

public interface IProjectPolicyRepository
{
    Task<IReadOnlyList<SanitizationRule>> LoadAsync(string projectRoot, CancellationToken cancellationToken = default);
    Task SaveAsync(string projectRoot, IReadOnlyList<SanitizationRule> rules, CancellationToken cancellationToken = default);
}

