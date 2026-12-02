// sanitizer-mcp.exe — deprecated stub.
//
// The MCP server path was removed: project folders are self-describing via
// CONNECT.md, so any assistant reads them from the files directly. This stub
// exists only so packaging\build.ps1 still compiles; it does nothing but
// report that MCP is no longer used. The build line that produces it (and any
// manifest/installer reference) can be deleted when convenient.
using System;

internal static class SanitizerMcp
{
    private static int Main(string[] args)
    {
        Console.Error.WriteLine(
            "Sanitizer no longer ships an MCP server. Each sanitized project " +
            "folder contains a CONNECT.md that explains how to query it, so " +
            "point your AI assistant at the folder directly.");
        return 0;
    }
}
