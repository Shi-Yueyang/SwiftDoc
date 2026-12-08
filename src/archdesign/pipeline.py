"""archdesign generation pipeline.

Stages 1-3 (record-guard extraction with the description graft + entrance
gate → functions cache, call-site analysis with guards and runtime arms →
fathers cache, AI enrichment of the son set → ``ai_desc`` back onto the
functions cache) are implemented. Stage 4 — docgen — is specced in
docs/archdesign-pipeline.md and lands next; ``run()`` completes the
analysis, then raises ``NotImplementedError`` so cli reports the honest
state.
"""

from archdesign.callsites import run_callsites
from archdesign.enrich import run_enrich
from archdesign.extract import run_extract


def run(root_dir: str, cache_dir: str, entrances: list[str],
        config_path: str, ai: str) -> None:
    """Run stages 1-3 for a validated config, then report what is pending."""
    records = run_extract(root_dir, cache_dir, entrances, config_path)
    fathers = run_callsites(root_dir, entrances, records, cache_dir)
    run_enrich(records, fathers, root_dir, cache_dir, ai)
    sites = sum(len(f["call_sites"]) for f in fathers)
    raise NotImplementedError(
        f"archdesign stage 4 (docgen) is not implemented yet — analysis and "
        f"enrichment complete: {len(fathers)} fathers, {sites} call sites; "
        f"functions and fathers caches ready at {cache_dir}"
    )
