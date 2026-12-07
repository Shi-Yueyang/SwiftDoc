"""archdesign stage 1: record-guard extraction + entrance validation gate.

Pure extraction via ``shared/parser`` in ``keep_all`` preprocess mode, then
archdesign's projection: identity, signature, ``normalized_body``. Call lists
are not cached — stage 2 re-derives call sites (with guards) by walking the
raw source, and preprocessed ``calls`` would only ever contradict it. The
parser's ``called_by``, function-level ``conditional_macros``, ``start_line``,
``body_code``, ``returns``, and the moduledesign AI fields are likewise not
written here. Globals and types are parser-internal inputs: read into memory,
never cached.

The run ends by hard-failing on any entrance that does not resolve to exactly
one function: stage 2 assumes clean names, so the gate lives with the data it
checks and no caller can run analysis without it (strict UX, CLAUDE.md
development conventions).
"""

import logging
import os

from _version import VERSION
from archdesign.entrances import validate_entrances
from shared.cache import write_json
from shared.models import FuncDef, FuncInput
from shared.parser import extract_all_globals, scan_all_functions, scan_project_types
from shared.utils import build_cache_name

logger = logging.getLogger(__name__)

# The one hash-free record archdesign's cache keeps per function.
_RECORD_FIELDS = ("name", "file", "return_type", "inputs", "normalized_body")
_INPUT_FIELDS = ("name", "type", "kind", "direction", "type_ref")


def _project_function(func: FuncDef) -> dict:
    """Reduce a parser record to archdesign's cache shape."""
    record: dict = {key: func.get(key) for key in _RECORD_FIELDS}
    inputs: list[FuncInput] = []
    for inp in record.get("inputs") or []:
        inputs.append({key: inp[key] for key in _INPUT_FIELDS if key in inp})
    record["inputs"] = inputs
    return record


def run_extract(root_dir: str, cache_dir: str, entrances: list[str],
                config_path: str) -> list[dict]:
    """Extract all functions in record-guard mode, write the cache, and
    validate every entrance resolves — aborting the run otherwise.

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
    )

    records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for func in functions:
        record = _project_function(func)
        key = (record["name"], record["file"])
        if key in seen:
            # keep_all surfaces #ifdef-variant definitions of one name in a
            # file (e.g. platform-specific bodies): the identity key is
            # (name, file), so the first one wins.
            logger.warning(
                "duplicate definition of %s in %s (variant branches); keeping the first",
                record["name"], record["file"],
            )
            continue
        seen.add(key)
        records.append(record)

    cache_path = os.path.join(
        cache_dir, f"{build_cache_name(root_dir, 'archdesign')}_functions.json")
    write_json(cache_path, {"version": VERSION, "functions": records})
    logger.info("archdesign: %s function records -> %s", len(records), cache_path)
    validate_entrances(entrances, records, config_path)
    return records
