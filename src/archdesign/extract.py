"""archdesign stage 1: record-guard extraction + entrance validation gate.

Pure extraction via ``shared/parser`` in ``keep_all`` preprocess mode, then
archdesign's projection: identity, signature, ``normalized_body``, and the
``guards`` of the preprocessor chain enclosing the **definition** — the
build(s) in which that body is the live one (`[]` = unconditional). Call
lists are not cached — stage 2 re-derives call sites (with guards) by
walking the raw source, and preprocessed ``calls`` would only ever
contradict it. The parser's ``called_by``, function-level
``conditional_macros``, ``start_line``, ``body_code``, ``returns``, and the
moduledesign AI fields are likewise not written here. Globals and types are
parser-internal inputs: read into memory, never cached.

This cache is also the **whole description store** by design: stage 3 owns
the one description field ``ai_desc`` (concise Chinese, under 20
characters), written onto these same records — no ``body_md5`` seal, no
failure marker; ``ai_desc`` present means it describes the record's current
``normalized_body``. That invariant is extraction's to maintain too: the
rewrite is read-modify-write, grafting each old ``ai_desc`` onto its
successor only on body-text equality (identity first, body-equal fallback
within one ``(name, file)``; a corrupt previous cache fails the run —
archdesign-local logic, not ``shared/compare.py``). A changed body's stale
description vanishes with it: absence is both the staleness signal and
stage 3's retry queue.

``keep_all`` parses the union of macro branches, so one ``#ifdef``-variant
function in one file yields **one record per variant body** — the identity
key is `(name, file, guards)`. Each parser record is paired to its raw
definition by ``body_key`` equality (``guards.py`` documents the invariant
that makes this exact), not by position. Two records identical down to
``guards`` keep the first. Duplicate-definition logs — both the kept
variants and the collapsed identicals — are debug-level: duplicates are
expected shapes, not anomalies.

The run ends by hard-failing on any entrance that does not resolve to
exactly one file: stage 2 assumes clean names, so the gate lives with the
data it checks and no caller can run analysis without it (strict UX,
CLAUDE.md development conventions). Variant bodies in one file resolve to
that one file and are not ambiguity.
"""
import json
import logging
import os

from _version import VERSION
from archdesign.entrances import validate_entrances
from archdesign.guards import _function_defs, body_key, definition_guards, load_raw_tree
from shared.cache import write_json
from shared.models import FuncDef, FuncInput
from shared.parser import extract_all_globals, scan_all_functions, scan_project_types
from shared.utils import build_cache_name, fail, iter_progress

logger = logging.getLogger(__name__)

# The one hash-free record archdesign's cache keeps per function variant.
_RECORD_FIELDS = ("name", "file", "return_type", "inputs", "normalized_body")
_INPUT_FIELDS = ("name", "type", "kind", "direction", "type_ref")


def _cache_path(cache_dir: str, root_dir: str, kind: str) -> str:
    """One archdesign cache file of *kind* (``functions`` / ``fathers``)."""
    return os.path.join(
        cache_dir,
        f"{build_cache_name(root_dir, 'archdesign')}_{kind}.json")


def _project_function(func: FuncDef) -> dict:
    """Reduce a parser record to archdesign's cache shape."""
    record: dict = {key: func.get(key) for key in _RECORD_FIELDS}
    inputs: list[FuncInput] = []
    for inp in record.get("inputs") or []:
        inputs.append({key: inp[key] for key in _INPUT_FIELDS if key in inp})
    record["inputs"] = inputs
    return record


def _attach_definition_guards(records: list[dict]) -> None:
    """Pair each record with its raw definition and store that definition's
    enclosing chain as ``guards``.

    Grouped per `(name, file)`: matching ``body_key`` nodes pairs records to
    definitions regardless of traversal order; identical-body variants pair
    positionally. An unpairable record keeps ``guards: []`` with a warning.
    """
    groups: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        record["guards"] = []
        groups.setdefault((record["name"], record["file"]), []).append(record)

    trees: dict[str, object] = {}
    items = list(groups.items())
    for _idx, _total, item in iter_progress(items, "Tagging functions"):
        (name, file), group = item
        if file not in trees:
            try:
                trees[file] = load_raw_tree(file)
            except OSError as exc:
                logger.warning("cannot re-read %s for guard attribution: %s",
                               file, exc)
                continue
        defs = _function_defs(trees[file].root_node, name)
        keys = [(body_key(node), definition_guards(node)) for node in defs]
        taken: set[int] = set()
        for record in group:
            hit = next((i for i, (key, _g) in enumerate(keys)
                        if i not in taken and key == record["normalized_body"]),
                       None)
            if hit is None:
                logger.warning(
                    "could not pair the cached body of %s in %s with a raw "
                    "definition (preprocessing changed it); recording no "
                    "definition guards", name, file)
                continue
            taken.add(hit)
            record["guards"] = keys[hit][1]
        if len(group) > 1:
            logger.debug(
                "duplicate definition of %s in %s (%d #ifdef-variant bodies); "
                "keeping all: %s", name, file, len(group),
                ", ".join(str(r["guards"]) for r in group))
        if len(defs) > len(group):
            logger.warning(
                "%s in %s has %d raw definitions but %d parsed records; the "
                "missing bodies never reached the cache",
                name, file, len(defs), len(group))


def _dedupe_identical(records: list[dict]) -> list[dict]:
    """Drop records identical down to `(name, file, guards)` — the
    pathological same-branch double definition — keeping the first."""
    kept: list[dict] = []
    seen: set[tuple[str, str, tuple]] = set()
    for record in records:
        key = (record["name"], record["file"], tuple(record["guards"]))
        if key in seen:
            logger.debug(
                "duplicate definition of %s in %s under the same guards %s; "
                "keeping the first", record["name"], record["file"],
                record["guards"])
            continue
        seen.add(key)
        kept.append(record)
    return kept


def _load_previous_records(cache_path: str) -> list[dict]:
    """The previous functions cache's records, for the description graft.

    A missing file is a first run (nothing to carry); a corrupt one
    aborts — silently reading nothing would void every paid description
    on disk (CLAUDE.md: no degraded modes)."""
    if not os.path.exists(cache_path):
        return []
    try:
        with open(cache_path, encoding="utf-8") as f:
            data = json.load(f)
        records = data["functions"]
        if not isinstance(records, list):
            raise ValueError("functions is not a list")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        fail(f"corrupt archdesign functions cache {cache_path}: {exc}")
    return [r for r in records if isinstance(r, dict)]


def _carry_descriptions(records: list[dict], previous: list[dict]) -> None:
    """Graft each old ``ai_desc`` onto its successor in *records*, only on
    body-text equality: identity ``(name, file, guards)`` first, then equal
    ``normalized_body`` within one ``(name, file)`` for drifted guard text
    and renames. First scan-order old record wins a body tie; an empty
    body never matches. Grafted descriptions keep the invariant —
    ``ai_desc`` present ⇔ it describes this record's current body."""
    described = [
        old for old in previous
        if isinstance(old.get("ai_desc"), str) and old["ai_desc"].strip()
        and old.get("normalized_body")
    ]
    by_identity: dict[tuple, dict] = {}
    by_file: dict[tuple[str, str], list[dict]] = {}
    for old in described:
        by_identity.setdefault(
            (old.get("name"), old.get("file"), tuple(old.get("guards") or [])),
            old)
        by_file.setdefault((old.get("name"), old.get("file")), []).append(old)

    for record in records:
        body = record.get("normalized_body")
        if not body:
            continue
        old = by_identity.get(
            (record["name"], record["file"], tuple(record["guards"])))
        if old is None or old["normalized_body"] != body:
            old = next(
                (o for o in by_file.get((record["name"], record["file"]), [])
                 if o["normalized_body"] == body), None)
        if old is not None:
            record["ai_desc"] = old["ai_desc"]


def run_extract(root_dir: str, cache_dir: str, entrances: list[str],
                config_path: str, code_stamp: str) -> list[dict]:
    """Extract all functions in record-guard mode, write the cache, and
    validate every entrance resolves — aborting the run otherwise.

    *code_stamp* (``pipeline.code_stamp``) rides the cache header: the
    freshness gate skips this stage wholesale when a later run's stamp
    equals the recorded one.

    Returns the exact list persisted — the data flow rule says downstream
    stages in this run read the live records, never reload the file
    (the JSON is for later runs and review).
    """
    # In-memory parser inputs: parameter type resolution needs types,
    # global-variable inputs need globals. Neither is cached by archdesign.
    types_data = scan_project_types(root_dir)
    global_vars = extract_all_globals(root_dir)

    functions = scan_all_functions(
        root_dir, types_data, global_vars, preprocess_mode="keep_all",
        progress="Extracting",
    )

    records = [_project_function(func) for func in functions]
    _attach_definition_guards(records)
    records = _dedupe_identical(records)

    cache_path = _cache_path(cache_dir, root_dir, "functions")
    _carry_descriptions(records, _load_previous_records(cache_path))
    write_json(cache_path, {"version": VERSION, "code_stamp": code_stamp,
                            "functions": records})
    logger.debug("archdesign: %s function records -> %s", len(records), cache_path)
    validate_entrances(entrances, records, config_path)
    return records
