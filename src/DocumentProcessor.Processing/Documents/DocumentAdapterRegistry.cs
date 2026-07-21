namespace DocumentProcessor.Processing.Documents;

public sealed class DocumentAdapterRegistry(IEnumerable<IDocumentAdapter> adapters)
{
    private readonly IReadOnlyList<IDocumentAdapter> _adapters = adapters.ToArray();
    public IDocumentAdapter? Find(DocumentFormat format) => _adapters.FirstOrDefault(adapter => adapter.Formats.Contains(format));
}
