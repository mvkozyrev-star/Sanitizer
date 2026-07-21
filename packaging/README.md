# Sanitizer 1.0.0 for Windows

Sanitizer removes sensitive information from confidential engineering documents, converts heavy source files into lightweight Markdown with an indexed set of extracted images, and creates a reviewed, AI-ready package that stays entirely on your local machine.

## Run

1. Extract the entire ZIP to a writable local folder.
2. Run `Sanitizer.exe` from that extracted folder.
3. If Windows SmartScreen appears, select **More info**, confirm that the application is Sanitizer, and select **Run anyway** only if this package came from the official repository release.

No separate .NET or Windows App SDK installation is required. This unsigned release targets Windows 11 on x64 PCs.

## Try the included demo

The `samples` folder contains fictional inputs and a reusable policy. Follow `samples/README.md` for the end-to-end judge walkthrough.

## Privacy

Sanitizer processes documents locally. It does not upload source files or call an AI service. Originals remain immutable; only reviewed, approved derivatives can enter the exported AI-ready workspace.

For source code, supported formats, and known limitations, visit:

https://github.com/mvkozyrev-star/Sanitizer
