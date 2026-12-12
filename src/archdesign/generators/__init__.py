"""archdesign document generators — each format module exports render_module.

The module model is built once by ``docgen.py``; a generator only turns it
into bytes of its format. Only markdown exists today; docx arrives later.
"""

from archdesign.generators.markdown import render_module

__all__ = ["render_module"]
