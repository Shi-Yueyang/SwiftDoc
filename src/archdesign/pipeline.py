"""archdesign generation pipeline.

Stages 1-2 (record-guard extraction + entrance gate → functions cache,
call-site guard analysis → fathers cache) are implemented. Stages 3-4 — son
enrichment (``sons.json``) and docgen — are specced in
docs/archdesign-pipeline.md and land next; ``run()`` completes the analysis,
then raises ``NotImplementedError`` so cli reports the honest state.
"""

from archdesign.callsites import run_callsites
from archdesign.extract import run_extract


def run(root_dir: str, cache_dir: str, entrances: list[str],
        config_path: str) -> None:
    """Run stages 1-2 for a validated config, then report what is pending."""
    records = run_extract(root_dir, cache_dir, entrances, config_path)
    fathers = run_callsites(root_dir, entrances, records, cache_dir)
    sites = sum(len(f["call_sites"]) for f in fathers)
    raise NotImplementedError(
        f"archdesign stages 3-4 (son enrichment, docgen) are not implemented "
        f"yet — analysis complete: {len(fathers)} fathers, {sites} call sites; "
        f"functions and fathers caches ready at {cache_dir}"
    )
