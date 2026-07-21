using DocumentProcessor.Core.Jobs;
using DocumentProcessor.Core.Projects;

namespace DocumentProcessor.Core.Tests;

public sealed class ProjectModelTests
{
    [Fact]
    public void Create_TrimsNameAndProvidesAllDefaultCategories()
    {
        var project = ProjectManifest.Create("  Central Utility  ");

        Assert.Equal("Central Utility", project.Name);
        Assert.Equal(11, project.Categories.Count);
        Assert.Contains(project.Categories, category => category.Id == "approved");
    }

    [Theory]
    [InlineData("")]
    [InlineData("CON")]
    [InlineData("Project.")]
    [InlineData("Bad<Name")]
    public void Create_RejectsUnsafeWindowsFolderNames(string name) =>
        Assert.Throws<ArgumentException>(() => ProjectManifest.Create(name));

    [Fact]
    public void NewJob_HasDurableStepForEveryPipelineStage()
    {
        var job = JobRecord.Create(Guid.NewGuid(), "Initial issue", ".");

        Assert.Equal(Enum.GetValues<ProcessingStepKind>().Length, job.Steps.Count);
        Assert.All(job.Steps, step => Assert.Equal(JobStatus.Pending, step.Status));
    }
}

