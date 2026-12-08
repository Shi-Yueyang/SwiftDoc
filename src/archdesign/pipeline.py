"""archdesign generation pipeline, behind a freshness gate.

``code_stamp`` digests every ``.c``/``.h`` byte under *root_dir* — the
exact set stages 1-2 consume, sorted, salted with the tool version: any
add, delete, rename, or edit flips it, a touch does not, and a VERSION
bump invalidates old caches by construction. When the recorded stamps
match this run's (and the fathers header still carries the same
``entrances`` list), stages 1-2 are skipped whole: their caches cross
into this run and are loaded instead of recomputed. The gate validates
entrances on both paths — a typo is fatal whether or not extraction
ran — and a corrupt cache on the skip path is a ``fail()``, never a
silent re-extract that would void every paid ``ai_desc`` the file holds.

Miss the gate (or delete the cache dir) and stages 1-2 run; stage 1's
graft carries ``ai_desc`` across that rewrite on body-text equality, so
a code edit re-pays the AI only for bodies that actually changed.

Stage 4 (docgen) is specced in docs/archdesign-pipeline.md and lands
next; ``run()`` completes stages 1-3, then raises
``NotImplementedError`` so cli reports the honest state.
"""

import hashlib
import json
import logging
import os

from _version import VERSION
from archdesign.callsites import run_callsites
from archdesign.enrich import run_enrich
from archdesign.entrances import validate_entrances
from archdesign.extract import _cache_path, run_extract
from shared.utils import collect_source_files, fail

logger = logging.getLogger(__name__)


def code_stamp(root_dir: str) -> str:
    """The freshness digest of *root_dir*'s sources: ``(path, bytes)`` of
    every walked ``.c``/``.h``, in sorted order, salted with ``VERSION``."""
    digest = hashlib.sha256(VERSION.encode("utf-8"))
    files = sorted(
        set(collect_source_files(root_dir, (".c",)))
        | set(collect_source_files(root_dir, (".h",))))
    for path in files:
        rel = os.path.relpath(path, root_dir).replace(os.sep, "/")
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        with open(path, "rb") as fh:
            digest.update(fh.read())
        digest.update(b"\0")
    return digest.hexdigest()


def _load_analysis_caches(cache_dir: str, root_dir: str, stamp: str,
                          entrances: list[str]) -> tuple[list, list] | None:
    """The previous run's ``(records, fathers)`` when this run's inputs are
    unchanged, else ``None`` (re-extract). Absent files are a miss;
    corrupt ones abort the run."""
    functions_path = _cache_path(cache_dir, root_dir, "functions")
    fathers_path = _cache_path(cache_dir, root_dir, "fathers")
    if not (os.path.exists(functions_path) and os.path.exists(fathers_path)):
        return None
    datas: list[dict] = []
    for path in (functions_path, fathers_path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            fail(f"corrupt archdesign cache {path}: {exc}")
        if not isinstance(data, dict):
            fail(f"corrupt archdesign cache {path}: not an object")
        datas.append(data)
    functions_data, fathers_data = datas
    if (functions_data.get("code_stamp") != stamp
            or fathers_data.get("code_stamp") != stamp
            or fathers_data.get("entrances") != entrances):
        return None
    records, fathers = (functions_data.get("functions"),
                        fathers_data.get("fathers"))
    if not isinstance(records, list) or not isinstance(fathers, list):
        fail(f"corrupt archdesign caches under {cache_dir}: "
             "functions/fathers lists missing")
    return records, fathers


def run(root_dir: str, cache_dir: str, entrances: list[str],
        config_path: str, ai: str) -> None:
    """Run stages 1-3 for a validated config, then report what is pending."""
    stamp = code_stamp(root_dir)
    cached = _load_analysis_caches(cache_dir, root_dir, stamp, entrances)
    if cached is not None:
        records, fathers = cached
        logger.info(
            "archdesign: code unchanged — stages 1-2 skipped, %s records "
            "and %s fathers loaded from cache", len(records), len(fathers))
        validate_entrances(entrances, records, config_path)
    else:
        records = run_extract(root_dir, cache_dir, entrances, config_path,
                              stamp)
        fathers = run_callsites(root_dir, entrances, records, cache_dir,
                                stamp)
    run_enrich(records, fathers, root_dir, cache_dir, ai, stamp)
    sites = sum(len(f["call_sites"]) for f in fathers)
    raise NotImplementedError(
        f"archdesign stage 4 (docgen) is not implemented yet — analysis and "
        f"enrichment complete: {len(fathers)} fathers, {sites} call sites; "
        f"functions and fathers caches ready at {cache_dir}"
    )
