"""moduledesign extraction orchestration over the pure ``shared.parser``.

CParser pairs pure extraction with moduledesign's AI-refresh policy
(``moduledesign.enrich``). Shared by nothing else — the slice owns it.
"""

from shared.models import GlobalVar, TypesData, FuncDef
from shared.parser import (
    extract_all_globals,
    scan_project_types,
    scan_all_functions,
)
from moduledesign.enrich import refresh_functions, refresh_type_definitions


class CParser:
    """C source parser — swift-doc's only language."""

    def extract_globals(self, project_dir: str, analyse_dirs: list[str] | None = None) -> list[GlobalVar]:
        return extract_all_globals(project_dir, analyse_dirs=analyse_dirs)

    def extract_types(
        self, project_dir: str, cache_dir: str, enable_ai: bool = True,
        ai_workers: int = 6,
    ) -> TypesData:
        fresh_types = scan_project_types(project_dir)
        return refresh_type_definitions(
            fresh_types, project_dir, cache_dir, enable_ai=enable_ai,
            ai_workers=ai_workers,
        )

    def extract_functions(
        self,
        project_dir: str,
        output_json_path: str,
        types_data: TypesData,
        global_vars: list[GlobalVar],
        enable_ai: bool = True,
        analyse_dirs: list[str] | None = None,
        defines: set | None = None,
        ai_workers: int = 6,
    ) -> list[FuncDef]:
        all_functions = scan_all_functions(project_dir, types_data, global_vars, analyse_dirs=analyse_dirs, defines=defines)
        refresh_functions(
            all_functions=all_functions,
            output_json_path=output_json_path,
            types_data=types_data,
            enable_ai=enable_ai,
            ai_workers=ai_workers,
        )
        return all_functions
