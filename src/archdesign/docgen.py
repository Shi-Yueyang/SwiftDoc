"""archdesign stage 4: docgen → one markdown file per configured module.

Data joining only; the text itself is the generator's job
(``generators/markdown.py``). The two caches arrive as the live lists of
the same run (the data-flow rule — no reload), and docgen joins them:

- a father's function record(s) by ``(name, file)``; every guard-variant
  body is one block inside the section — a ``###`` sub-heading only when
  there is more than one — with its own description, declaration, return
  type and inputs;
- each call-site row's son record(s) by ``(son, file)`` for the
  description cell: an external son (``file: null``) and a missing
  description both render as the literal ``no description``; a same-file
  son with several variant bodies lists each description under its
  definition guards, since one call-site row covers all of them;
- a son defined in several TUs keeps stage 2's one-row-per-file shape,
  and its name gains a file suffix so the rows are distinguishable:
  basename, or the path relative to ``root_dir`` when two candidates
  share a basename.

Exact duplicate rows — same son, file and condition — collapse at docgen
time (stage 2 keeps one row per textual call occurrence by design).

Presentation rules the cache cannot supply:

- ``format = "markdown"`` is the only implemented generator; ``docx``
  raises ``NotImplementedError``, which cli turns into a friendly failure.
- One ``{module name}.md`` per module in ``output_folder`` (created on
  demand). Illegal Windows filename characters and whitespace become
  ``_``; two module names sanitizing to the same file fail the run
  *before* anything is written — no partial documents.
- The 有效等价类 / 无效等价类 cells come from ``conditions.py`` while the
  son row is built: each condition piece is one bullet — simple guards,
  ``if`` arms and ``case``/``default`` arms are translated to Chinese,
  unsupported pieces fall back to the raw condition JSON — so docgen
  never interprets an arm itself.

Strict UX: a father or in-tree son without a function record means the
two caches disagree — a corrupt cache is a ``fail()``, never a degraded
document.
"""

import json
import logging
import os
import re

from archdesign.conditions import invalid_items, valid_items
from archdesign.generators.markdown import render_module
from shared.utils import fail, iter_progress

logger = logging.getLogger(__name__)

_SUPPORTED_FORMATS = ("markdown",)
_PLACEHOLDER = "no description"
# Windows forbids these in filenames. Names are display text, so sanitize
# rather than reject; a post-sanitize collision still fails the run.
_ILLEGAL_FILENAME_CHARS = '<>:"/\\|?*'


def _description(obj: dict) -> str:
    """The cached ``ai_desc`` when present, else the literal placeholder."""
    desc = obj.get("ai_desc")
    return desc if isinstance(desc, str) and desc.strip() else _PLACEHOLDER


def _guards_label(guards: list[str]) -> str:
    """The label of one guard-variant body: its conjunction, or 无条件."""
    return " && ".join(guards) if guards else "无条件"


def _records_by_pair(
        records: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Function records indexed by ``(name, file)``, cache order kept —
    several records are the ``#ifdef``-variant bodies of one name."""
    index: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        index.setdefault((record["name"], record["file"]), []).append(record)
    return index


def _multi_file_sons(fathers: list[dict]) -> dict[str, set[str]]:
    """Son names resolved to more than one in-tree file — the rows that
    need a file suffix to stay distinguishable."""
    files: dict[str, set[str]] = {}
    for father in fathers:
        for row in father.get("call_sites") or []:
            if row["file"]:
                files.setdefault(row["son"], set()).add(row["file"])
    return {name: paths for name, paths in files.items() if len(paths) > 1}


def _son_label(son: str, file: str | None,
               multi_files: dict[str, set[str]], root_dir: str) -> str:
    """A son's table name; a multi-TU son carries the file, basename first."""
    files = multi_files.get(son)
    if not files or file is None:
        return son
    base = os.path.basename(file)
    if sum(os.path.basename(path) == base for path in files) > 1:
        shown = os.path.relpath(file, root_dir).replace(os.sep, "/")
    else:
        shown = base
    return f"{son}（{shown}）"


def _son_description(
        son: str, file: str | None,
        index: dict[tuple[str, str], list[dict]]) -> str:
    """The description cell of one call-site row. An external son has no
    record; same-file variant bodies each contribute their description
    under their definition guards."""
    if file is None:
        return _PLACEHOLDER
    records = index.get((son, file))
    if not records:
        fail(f"archdesign docgen: no function record for son {son} in "
             f"{file} — the analysis caches are out of sync; delete the "
             "cache dir and re-run")
    if len(records) == 1:
        return _description(records[0])
    return "；".join(
        f"{_guards_label(record.get('guards') or [])}："
        f"{_description(record)}"
        for record in records)


def _unique_sites(sites: list[dict]) -> list[dict]:
    """Collapse exact duplicate call-site rows (same son, file, condition),
    keeping source order — stage 2 emits one row per textual occurrence."""
    seen: set[tuple] = set()
    unique: list[dict] = []
    for row in sites:
        key = (row["son"], row["file"],
               json.dumps(row["condition"], ensure_ascii=False,
                          sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _father_block(father: dict,
                  index: dict[tuple[str, str], list[dict]],
                  multi_files: dict[str, set[str]], root_dir: str) -> dict:
    """Join one father's record variants and call-site rows."""
    records = index.get((father["name"], father["file"]))
    if not records:
        fail(f"archdesign docgen: no function record for entrance "
             f"{father['name']} in {father['file']} — the analysis caches "
             "are out of sync; delete the cache dir and re-run")
    variants = [
        {
            "guards": list(record.get("guards") or []),
            "description": _description(record),
            "declaration": record.get("declaration"),
            "return_type": record.get("return_type"),
            # The parser emits globals from a set union, so the raw list
            # order shifts between processes; sorting by name keeps a
            # regenerated document stable.
            "inputs": [
                {
                    "name": inp["name"],
                    "direction": inp.get("direction") or "",
                    "description": _description(inp),
                }
                for inp in sorted(record.get("inputs") or [],
                                  key=lambda entry: entry["name"])
            ],
        }
        for record in records
    ]
    sons = [
        {
            "name": _son_label(row["son"], row["file"], multi_files,
                               root_dir),
            "description": _son_description(row["son"], row["file"], index),
            "valid": valid_items(row["condition"]),
            "invalid": invalid_items(row["condition"]),
        }
        for row in _unique_sites(father.get("call_sites") or [])
    ]
    return {
        "name": father["name"],
        "callers": list(father.get("callers") or []),
        "variants": variants,
        "sons": sons,
    }


def _module_document(module: dict, fathers_by_name: dict[str, dict],
                     index: dict[tuple[str, str], list[dict]],
                     multi_files: dict[str, set[str]],
                     root_dir: str) -> dict:
    """The generator input for one module, fathers in config order."""
    fathers: list[dict] = []
    for entrance in module["entrances"]:
        father = fathers_by_name.get(entrance)
        if father is None:
            fail(f"archdesign docgen: no call-site record for entrance "
                 f"{entrance} — the analysis caches are out of sync; "
                 "delete the cache dir and re-run")
        fathers.append(
            _father_block(father, index, multi_files, root_dir))
    return {"name": module["name"], "fathers": fathers}


def _filename(module_name: str) -> str:
    """One module's markdown filename, sanitized for Windows."""
    name = "".join(
        "_" if (ch in _ILLEGAL_FILENAME_CHARS or ord(ch) < 32) else ch
        for ch in module_name)
    name = re.sub(r"\s+", "_", name).strip(" .")
    return f"{name or 'module'}.md"


def run_docgen(records: list[dict], fathers: list[dict], modules: list[dict],
               root_dir: str, output_folder: str,
               doc_format: str) -> list[str]:
    """Render every module and write one file per module; return the paths.

    The module model is joined and fully rendered before the first write,
    so a data or filename collision leaves no partial document set. A
    freshness-gate hit hands in the cached lists unchanged; entrances
    validated on that path, so every father here has its record.
    """
    if doc_format not in _SUPPORTED_FORMATS:
        raise NotImplementedError(
            f"archdesign stage 4 (docgen): format '{doc_format}' is not "
            'implemented yet — set format = "markdown" in the config')

    index = _records_by_pair(records)
    fathers_by_name = {father["name"]: father for father in fathers}
    multi_files = _multi_file_sons(fathers)

    jobs: list[tuple[dict, str]] = []
    claimed: dict[str, str] = {}
    for module in modules:
        filename = _filename(module["name"])
        key = os.path.normcase(filename)
        if key in claimed:
            fail(f"archdesign docgen: module names {claimed[key]!r} and "
                 f"{module['name']!r} both map to {filename!r}; rename one")
        claimed[key] = module["name"]
        jobs.append((module, filename))

    rendered: list[tuple[str, str]] = []
    for _idx, _total, (module, filename) in iter_progress(
            jobs, "Generating docs"):
        doc = _module_document(module, fathers_by_name, index, multi_files,
                               root_dir)
        rendered.append((filename, render_module(doc)))

    os.makedirs(output_folder, exist_ok=True)
    paths: list[str] = []
    for filename, text in rendered:
        path = os.path.join(output_folder, filename)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        logger.info("archdesign: wrote %s", path)
        paths.append(path)
    return paths
