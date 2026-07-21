# Third-party notices

The application uses these redistributable open-source components. Versions are pinned in `Directory.Packages.props`; transitive dependencies are captured by NuGet restore and audited during release validation.

| Component | Purpose | License |
|---|---|---|
| PdfPig | Local searchable-PDF text and metadata extraction | Apache License 2.0 |
| SkiaSharp and SkiaSharp.NativeAssets.Win32 | Local image decoding, pixel redaction, and PNG encoding | MIT |
| CommunityToolkit.Mvvm | MVVM support | MIT |
| Microsoft.Data.Sqlite / SQLitePCLRaw | Rebuildable local search index | MIT / SQLite terms distributed by the packages |
| Serilog | Local structured operational logging | Apache License 2.0 |
| xUnit and coverlet | Development and automated testing | Apache License 2.0 / MIT |

License texts and metadata are available from the packages. PdfPig: https://www.nuget.org/packages/PdfPig/0.1.14. SkiaSharp: https://www.nuget.org/packages/SkiaSharp/4.150.1.

Windows OCR, Windows PDF rendering, WinUI 3, and the Windows App SDK are Microsoft platform components used under their applicable Microsoft licenses.
