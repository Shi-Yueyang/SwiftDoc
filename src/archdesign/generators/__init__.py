"""archdesign document generators — each format module exports
``EXTENSION`` and ``render_module(doc) -> bytes``.

The module model is built once by ``docgen.py``; a generator only turns it
into the bytes of its format. Docgen writes bytes for every format, so a
new format is one module plus a registry entry.
"""

from types import ModuleType

from archdesign.generators import docx, markdown

_GENERATORS: dict[str, ModuleType] = {
    "markdown": markdown,
    "docx": docx,
}


def get_generator(doc_format: str) -> ModuleType:
    """The generator module for *doc_format*; unimplemented formats are loud."""
    try:
        return _GENERATORS[doc_format]
    except KeyError:
        raise NotImplementedError(
            f"archdesign stage 4 (docgen): format '{doc_format}' is not "
            f"implemented yet — allowed formats: "
            f"{', '.join(_GENERATORS)}") from None


__all__ = ["get_generator"]
