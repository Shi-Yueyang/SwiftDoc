"""archdesign stage 3: AI enrich → the functions cache.

Runs after stage 2, on the live objects: the description scope is the
**son set** — the distinct ``(son, file)`` of the call-site rows, every
guard-variant record behind each name — so only functions a father
actually calls are ever paid for. External sons (``file: null``) have no
record and no body; they render without a description.

Stage 1's graft rule guarantees a present ``ai_desc`` describes this
exact body, so there is nothing to re-check: every son record **lacking**
``ai_desc`` gets one AI call, and only a successful call writes the
field. A failure (retries exhausted in ``shared/ai.py``) leaves the
absence — logged at INFO per record and tallied in the stage's INFO
summary — the next run enriches it again; no failure marker is ever
cached.

Enrich is the sole writer of ``ai_desc``: it mutates the live records
and atomically rewrites the functions cache **after every AI response**,
so an interrupt never loses a paid description — the next run's stage-1
graft carries whatever landed. A final rewrite closes the stage, leaving
written file equal to returned records, per the data flow rule. Every
rewrite carries stage 1's ``code_stamp`` header through unchanged:
enrichment and the freshness gate stay orthogonal.

The prompt anchors on the record's ``return_type`` + ``inputs``, then
the **readable body re-derived from the raw tree** — ``normalized_body``
is whitespace-destroyed and the cache holds no ``body_code``, so the same
``body_key`` equality pairing stage 1 used fetches the definition's own
text, truncated as moduledesign's prompt truncates. The ask: what the
function accomplishes from its father's perspective, 简洁中文、不超过
20 字 — the same Chinese prompt culture as ``shared/ai.py``.
"""

import logging
from textwrap import dedent

from _version import VERSION
from archdesign.extract import _cache_path
from archdesign.guards import _function_defs, body_key, load_raw_tree
from shared.ai import AI_FAILED, call_ai_from_config
from shared.cache import write_json
from shared.utils import iter_progress

logger = logging.getLogger(__name__)

# The one description field enrich owns, and the body budget shared/ai.py's
# function prompt uses.
_DESC_FIELD = "ai_desc"
_BODY_CHARS = 1500


def _son_records(records: list[dict], fathers: list[dict]) -> list[dict]:
    """Records lacking ``ai_desc`` whose `(name, file)` is a call-site son —
    every guard variant of such a file, in cache order."""
    sons = {(row["son"], row["file"])
            for father in fathers for row in father["call_sites"]
            if row["file"]}
    return [r for r in records
            if (r["name"], r["file"]) in sons and not r.get(_DESC_FIELD)]


def _body_sources(files: set[str]) -> dict[str, list[tuple[str, str]]]:
    """Per source file, the ``(body_key, readable body)`` pairs of every
    definition, raw trees read once per file."""
    sources: dict[str, list[tuple[str, str]]] = {}
    for file in sorted(files):
        try:
            root = load_raw_tree(file).root_node
        except OSError as exc:
            logger.warning("cannot re-read %s for the description prompt: %s",
                           file, exc)
            sources[file] = []
            continue
        pairs: list[tuple[str, str]] = []
        for node in _function_defs(root, None):
            body = node.child_by_field_name("body")
            if body is None:
                continue
            text = body.text.decode(errors="replace")
            if text.startswith("{") and text.endswith("}"):
                text = text[1:-1].strip()
            pairs.append((body_key(node), text))
        sources[file] = pairs
    return sources


def _prompt(record: dict, body: str) -> str:
    """One function, one variant: the signature anchors, the readable body,
    and the ask — father's perspective, 简洁中文、不超过 20 字."""
    inputs = "\n".join(
        f"- {inp['name']}（{inp.get('type') or '?'}）"
        for inp in record.get("inputs") or []) or "无"
    return dedent(
        f"""
        你是一个嵌入式C代码分析专家。以下函数被它的调用方（父函数）直接调用。
        请用简洁的中文描述它对调用方完成了什么，不超过20个字。
        直接输出描述文字本身，不要任何前缀、引号或标点之外的内容。

        函数名：{record['name']}
        返回值：{record.get('return_type') or 'void'}
        参数列表：
        {inputs}

        函数体代码：
        {body[:_BODY_CHARS]}
        """
    ).strip()


def run_enrich(records: list[dict], fathers: list[dict], root_dir: str,
               cache_dir: str, ai: str, code_stamp: str) -> list[dict]:
    """Describe every son record lacking ``ai_desc``, persisting after each
    AI response; ``ai = "off"`` skips the stage entirely — carried
    descriptions survive untouched. Every rewrite carries stage 1's
    ``code_stamp`` header along, so enriching never invalidates the gate."""
    if ai != "on":
        return records
    cache_path = _cache_path(cache_dir, root_dir, "functions")
    header = {"version": VERSION, "code_stamp": code_stamp}
    targets = _son_records(records, fathers)
    if targets:
        sources = _body_sources({r["file"] for r in targets})
        described = 0
        try:
            for _idx, _total, record in iter_progress(targets,
                                                      "Describing sons"):
                body = next(
                    (text for key, text in sources.get(record["file"], [])
                     if key == record["normalized_body"]), None)
                if body is None:
                    # stage 1 paired this body, so this only happens when
                    # the raw file could not be re-read: the normalized
                    # text is the best body the prompt can get.
                    body = record["normalized_body"]
                response = call_ai_from_config(_prompt(record, body))
                text = (" ".join(str(response).split())
                        if response else "")
                if text and text != AI_FAILED:
                    record[_DESC_FIELD] = text
                    described += 1
                else:
                    logger.info(
                        "%s in %s -- ai call failed",
                        record["name"], record["file"])
                # atomic rewrite after every response: a paid answer never
                # dies with an interrupt, the next run grafts what landed
                write_json(cache_path, {**header, "functions": records})
        except KeyboardInterrupt:
            # belt flush: lands a description caught between assignment
            # and the per-response write, so the report below is exact
            write_json(cache_path, {**header, "functions": records})
            logger.info("archdesign: enrich interrupted — %s/%s son records "
                        "described, everything saved to %s; the undescribed "
                        "sons retry next run",
                        described, len(targets), cache_path)
            raise
        failed = len(targets) - described
        logger.info("archdesign: described %s/%s son records%s",
                    described, len(targets),
                    f" — {failed} will retry next run" if failed else "")

    write_json(cache_path, {**header, "functions": records})
    return records
