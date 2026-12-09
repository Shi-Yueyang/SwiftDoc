"""archdesign stage 3: AI enrich → the functions cache.

Runs after stage 2, on the live objects: the description scope is the
**son set plus the father set** — the distinct ``(son, file)`` of the
call-site rows plus every configured father's ``(name, file)``, every
guard-variant record behind each name. A son is described from its
caller's perspective; a father that nothing in scope calls is described
as the entry function it is, so its own section has a summary. Father
records also carry an ``ai_desc`` on **every input entry** — the input
layer the document renders in the entrance's input table. Sons' inputs are
never described: no depth-1 section renders them. External sons
(``file: null``) have no record and no body; they render without a
description.

Stage 1's graft rule guarantees a present ``ai_desc`` describes its object's
current state, so there is nothing to re-check: every record lacking a
summary gets one AI call, and every undescribed input entry of a father gets
one more; only a successful call writes the field. A failure (retries
exhausted in ``shared/ai.py``) leaves the absence — logged at INFO per item
and tallied in the stage's INFO summary — the next run enriches it again;
no failure marker is ever cached.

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
text, truncated as moduledesign's prompt truncates. The ask: what a son
accomplishes from its father's perspective, or what a father accomplishes
as an entry function, and — for a father's input entry — what that input
supplies or consumes; 简洁中文、不超过 20 字, the same Chinese prompt
culture as ``shared/ai.py``. A record that is both a son and a father is
described once as a function, from the caller's perspective.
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


def _son_pairs(fathers: list[dict]) -> set[tuple[str, str]]:
    """The distinct ``(son, file)`` of every call-site row."""
    return {(row["son"], row["file"])
            for father in fathers for row in father["call_sites"]
            if row["file"]}


def _target_records(records: list[dict], fathers: list[dict]) -> list[dict]:
    """Records lacking ``ai_desc`` in the enrichment scope — a call-site son
    or a configured father — every guard variant of such a file, in cache
    order."""
    scoped = _son_pairs(fathers) | {(f["name"], f["file"]) for f in fathers}
    return [r for r in records
            if (r["name"], r["file"]) in scoped and not r.get(_DESC_FIELD)]


def _input_targets(records: list[dict],
                   fathers: list[dict]) -> list[tuple[dict, dict]]:
    """``(record, input)`` pairs lacking ``ai_desc`` on configured fathers —
    the input layer is described for entrances only, every guard variant,
    in cache order. Sons' inputs are never targeted."""
    father_pairs = {(f["name"], f["file"]) for f in fathers}
    items: list[tuple[dict, dict]] = []
    for record in records:
        if (record["name"], record["file"]) not in father_pairs:
            continue
        for inp in record.get("inputs") or []:
            if not inp.get(_DESC_FIELD):
                items.append((record, inp))
    return items


def _body_of(record: dict,
             sources: dict[str, list[tuple[str, str]]]) -> str:
    """The readable raw body paired to *record*, or its normalized text when
    the raw file could not be re-read (stage 1 paired this body, so this is
    only the unreadable-file fallback)."""
    body = next((text for key, text in sources.get(record["file"], [])
                 if key == record["normalized_body"]), None)
    return body if body is not None else record["normalized_body"]


def _clean_response(response: str | None) -> str:
    """The response as one line; empty, falsy and the failure sentinel all
    mean "no description"."""
    text = " ".join(str(response).split()) if response else ""
    return "" if text == AI_FAILED else text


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


_SON_STANCE = ("以下函数被它的调用方（父函数）直接调用。请用简洁的中文描述"
               "它对调用方完成了什么，不超过20个字。")
_FATHER_STANCE = ("以下函数是软件架构中的一个入口函数。请用简洁的中文描述"
                  "这个入口函数整体完成了什么，不超过20个字。")


def _prompt(record: dict, body: str, is_son: bool) -> str:
    """One function, one variant: the signature anchors, the readable body,
    and the ask — the caller's perspective for a son, the entrance's own for
    a father nothing in scope calls; 简洁中文、不超过 20 字."""
    inputs = "\n".join(
        f"- {inp['name']}（{inp.get('type') or '?'}）"
        for inp in record.get("inputs") or []) or "无"
    stance = _SON_STANCE if is_son else _FATHER_STANCE
    return dedent(
        f"""
        你是一个嵌入式C代码分析专家。{stance}
        直接输出描述文字本身，不要任何前缀、引号或标点之外的内容。

        函数名：{record['name']}
        返回值：{record.get('return_type') or 'void'}
        参数列表：
        {inputs}

        函数体代码：
        {body[:_BODY_CHARS]}
        """
    ).strip()


def _input_prompt(record: dict, inp: dict, body: str) -> str:
    """One input entry of a father: the signature anchors, every sibling
    input, the readable body, and the ask — what this input supplies or
    consumes, 简洁中文、不超过 20 字."""
    siblings = "\n".join(
        f"- {i['name']}（{i.get('type') or '?'}，{i.get('kind') or '?'}，"
        f"{i.get('direction') or '?'}）"
        for i in record.get("inputs") or []) or "无"
    return dedent(
        f"""
        你是一个嵌入式C代码分析专家。以下函数是软件架构中的一个入口函数；
        请用简洁的中文描述其中某个输入量的含义和作用，不超过20个字。
        直接输出描述文字本身，不要任何前缀、引号或标点之外的内容。

        函数名：{record['name']}
        返回值：{record.get('return_type') or 'void'}
        待描述的输入：
        名称：{inp['name']}
        类型：{inp.get('type') or '?'}
        类别：{inp.get('kind') or '?'}
        方向：{inp.get('direction') or '?'}

        全部输入：
        {siblings}

        函数体代码：
        {body[:_BODY_CHARS]}
        """
    ).strip()


def run_enrich(records: list[dict], fathers: list[dict], root_dir: str,
               cache_dir: str, ai: str, code_stamp: str) -> list[dict]:
    """Describe every scoped record (son or father) and every undescribed
    input of a father, persisting after each AI response; ``ai = "off"``
    skips the stage — carried descriptions survive untouched. Every rewrite
    carries stage 1's ``code_stamp`` header along, so enriching never
    invalidates the gate."""
    if ai != "on":
        return records
    cache_path = _cache_path(cache_dir, root_dir, "functions")
    header = {"version": VERSION, "code_stamp": code_stamp}

    def save() -> None:
        """Atomic rewrite after every response: a paid answer never dies
        with an interrupt, the next run grafts what landed."""
        write_json(cache_path, {**header, "functions": records})

    sons = _son_pairs(fathers)
    summaries = _target_records(records, fathers)
    inputs = _input_targets(records, fathers)
    if summaries or inputs:
        sources = _body_sources({r["file"] for r in summaries}
                                | {r["file"] for r, _inp in inputs})
        described = 0
        described_inputs = 0
        try:
            for _idx, _total, record in iter_progress(summaries,
                                                      "Describing functions"):
                body = _body_of(record, sources)
                response = call_ai_from_config(
                    _prompt(record, body,
                            (record["name"], record["file"]) in sons))
                text = _clean_response(response)
                if text:
                    record[_DESC_FIELD] = text
                    described += 1
                else:
                    logger.info("%s in %s -- ai call failed",
                                record["name"], record["file"])
                save()
            for _idx, _total, item in iter_progress(inputs,
                                                    "Describing inputs"):
                record, inp = item
                body = _body_of(record, sources)
                response = call_ai_from_config(
                    _input_prompt(record, inp, body))
                text = _clean_response(response)
                if text:
                    inp[_DESC_FIELD] = text
                    described_inputs += 1
                else:
                    logger.info("%s input %s in %s -- ai call failed",
                                record["name"], inp["name"], record["file"])
                save()
        except KeyboardInterrupt:
            # belt flush: lands a description caught between assignment and
            # the per-response write, so the report below is exact
            save()
            logger.info("archdesign: enrich interrupted — %s/%s function "
                        "records and %s/%s input descriptions written, "
                        "everything saved to %s; the rest retries next run",
                        described, len(summaries), described_inputs,
                        len(inputs), cache_path)
            raise
        if summaries:
            failed = len(summaries) - described
            logger.info("archdesign: described %s/%s function records%s",
                        described, len(summaries),
                        f" — {failed} will retry next run" if failed else "")
        if inputs:
            failed = len(inputs) - described_inputs
            logger.info("archdesign: described %s/%s input descriptions%s",
                        described_inputs, len(inputs),
                        f" — {failed} will retry next run" if failed else "")

    save()
    return records
