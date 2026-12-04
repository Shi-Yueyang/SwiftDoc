"""Pure C extraction for all document types (the project's only language).

Scan/extract only — no AI enrichment, no cache writes. Enrichment policy is
per-slice (see ``moduledesign.enrich``). Data shapes: ``shared.models``.
"""

from shared.parser.globals import extract_all_globals
from shared.parser.types import collect_type_definitions_with_comments, scan_project_types
from shared.parser.functions import scan_all_functions

__all__ = [
    "extract_all_globals",
    "collect_type_definitions_with_comments",
    "scan_project_types",
    "scan_all_functions",
]
