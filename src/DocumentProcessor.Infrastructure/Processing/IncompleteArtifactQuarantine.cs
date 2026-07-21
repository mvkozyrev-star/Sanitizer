using DocumentProcessor.Storage.Projects;

namespace DocumentProcessor.Infrastructure.Processing;

public sealed record IncompleteArtifact(string FullPath, string RelativePath);

public sealed class IncompleteArtifactQuarantine
{
    public void Move(string projectRoot, Guid jobId, IReadOnlyList<IncompleteArtifact> artifacts)
    {
        foreach (var artifact in artifacts.Where(artifact => File.Exists(artifact.FullPath)))
        {
            var safeName = artifact.RelativePath.Replace('/', '_').Replace('\\', '_');
            var destination = ProjectFileSystem.ResolveInsideRoot(projectRoot, $"working/quarantine/{jobId:N}/{safeName}");
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Move(artifact.FullPath, destination, overwrite: true);
        }
    }
}

