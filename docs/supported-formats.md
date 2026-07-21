# Supported formats

This table describes implemented output. Originals are always preserved and are never exported.

| Format | Local extraction | Sanitized output | Verification and limitations | AI workspace |
|---|---|---|---|---|
| TXT / Markdown | UTF-8 and BOM-marked UTF-16 | Markdown/text with Delete or literal Mask | Independent text and final-export scans | Yes, after review and approval |
| CSV | Text preserved in a fenced CSV block | Sanitized Markdown | Independent text and final-export scans | Yes, after review and approval |
| DOCX | Body, tables, headers, footers, footnotes, endnotes, comments, properties, and supported embedded raster images | Normalized Markdown and sanitized PNG images | Hidden text/properties are included in canonical review text. Unsupported embedded vector media blocks visual-target approval. | Yes, after review and approval |
| XLSX | Cached cell values, shared and inline strings, sheets, properties, and supported embedded raster images | Markdown tables and sanitized PNG images | Formulas use cached values; formatting, macros, and spreadsheet behavior are not exported. | Yes, after review and approval |
| PPTX | Slide text, speaker notes, properties, and supported embedded raster images | Markdown and sanitized PNG images | Animations, video, and unsupported vector media are not exported and block relevant visual-target approval. | Yes, after review and approval |
| Searchable PDF | Extractable text, properties, locally rendered pages, and OCR | Page-marked Markdown and permanently rewritten PNG pages | No sanitized PDF is produced. PNGs are re-encoded and OCR-scanned after pixel redaction. | Yes, after review and approval |
| Scanned PDF | Local Windows rendering and OCR | OCR-derived Markdown and permanently rewritten PNG pages | Requires a compatible installed Windows OCR language. Blank or unverifiable OCR remains blocked. | Yes, after review and approval |
| PNG / JPEG / TIFF / BMP / WebP | Local image decode and Windows OCR | Re-encoded PNG with source pixels replaced in matched regions plus OCR-derived Markdown | Requires compatible Windows OCR language; images are capped at 100 million pixels. | Yes, after review and approval |
| ZIP | Guarded recursive extraction followed by content-signature routing | Depends on each contained format | Traversal, unsafe Windows paths, links, collisions, bombs, excessive depth, and partial publication are rejected. | Supported leaves only, after approval |
| DWG / DXF and proprietary engineering formats | Preserved as immutable originals | None | Explicitly unsupported for sanitization; never eligible for Ready for AI | No |

Actual format signatures route PDF, Office, image, and ZIP content; changing an extension does not make a binary file trusted. Office output is normalized rather than a sanitized native Office file. PDF output is Markdown plus sanitized page images, not a sanitized PDF.

Windows OCR is local and does not upload content. If OCR is unavailable, uncertain, or cannot verify a selected visual target, approval is blocked and the original remains safe.
