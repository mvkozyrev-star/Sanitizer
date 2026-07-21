namespace DocumentProcessor.Export.Tests;

public sealed class ArchitectureBoundaryTests
{
    [Fact]
    public void ExportAssembly_DoesNotReferenceWinUi() =>
        Assert.DoesNotContain(typeof(DocumentProcessor.Export.ExportAssemblyMarker).Assembly.GetReferencedAssemblies(), reference => reference.Name == "Microsoft.WinUI");
}

