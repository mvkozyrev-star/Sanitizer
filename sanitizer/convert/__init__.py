"""Document conversion: source files -> Markdown + extracted images."""
from .converter import ConversionResult, convert_document

__all__ = ["convert_document", "ConversionResult"]
