using DocumentProcessor.Application.Projects;

namespace DocumentProcessor.App.Tests;

public sealed class ApplicationBoundaryTests
{
    [Fact]
    public void ApplicationUseCases_DoNotReferenceWinUi() =>
        Assert.DoesNotContain(typeof(ProjectService).Assembly.GetReferencedAssemblies(), reference => reference.Name == "Microsoft.WinUI");
}

