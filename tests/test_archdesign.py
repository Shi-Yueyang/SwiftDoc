"""archdesign: v3 config schema, stage-1 extraction, entrance validation."""

import json
import logging
import os

import pytest
from docx import Document

import archdesign
from archdesign.conditions import invalid_items, valid_items
from archdesign.config import ARCHDESIGN_CONFIG_TEMPLATE, load_toml
from archdesign.docgen import run_docgen
from archdesign.entrances import validate_entrances
from cli import dispatch, main
from tests.helpers import make_project, write_config

BASE = 'type = "archdesign"\nroot_dir = "."\n'


def modules_toml(entrances_json: str, name: str = "M") -> str:
    """One [[modules]] table holding *entrances_json*."""
    return (f'[[modules]]\nname = "{name}"\n'
            f"entrances = {entrances_json}\n")


ONE_MODULE = modules_toml('["main"]')
MINIMAL = BASE + ONE_MODULE


def _cache_file(cache_dir: str, kind: str = "functions") -> str:
    """The archdesign cache of *kind* under *cache_dir*."""
    matches = [m for m in os.scandir(cache_dir) if f"_archdesign_{kind}." in m.name]
    assert len(matches) == 1, f"expected one {kind} cache, got {[m.name for m in matches]}"
    return matches[0].path


class TestConfig:
    def test_minimal_config_loads(self, tmp_path):
        cfg = write_config(tmp_path, MINIMAL)
        config = load_toml(cfg)
        assert config["type"] == "archdesign"
        assert config["root_dir"] == "."
        assert config["modules"] == [{"name": "M", "entrances": ["main"]}]
        assert config["entrances"] == ["main"]
        assert config["output_folder"] == "out"
        assert config["verbose"] is False
        assert config["format"] == "docx"
        assert config["ai"] == "off"
        assert config["cache_dir"] == ""

    def test_root_dir_required(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\n' + ONE_MODULE)
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err

    def test_modules_required(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE)
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "modules must be a non-empty list" in capsys.readouterr().err

    def test_legacy_top_level_entrances_gets_guided_error(self, tmp_path,
                                                          capsys):
        cfg = write_config(tmp_path, BASE + 'entrances = ["main"]\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "v2 'entrances' key" in captured
        assert "replaced by" in captured and "[[modules]]" in captured

    def test_modules_empty_list_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + "modules = []\n")
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "modules must be a non-empty list" in capsys.readouterr().err

    def test_module_missing_name_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path,
            BASE + '[[modules]]\nentrances = ["main"]\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "name must be a non-empty string" in capsys.readouterr().err

    def test_module_unknown_key_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path, BASE + '[[modules]]\nname = "M"\n'
            'entrances = ["main"]\nstyle = "plain"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "unknown key(s) style in modules[0]" in capsys.readouterr().err

    def test_module_empty_entrances_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + modules_toml("[]"))
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "entrances must be a non-empty list" in capsys.readouterr().err

    def test_module_entrances_non_string_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + modules_toml("[42]"))
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "entrances[0] must be a non-empty string" \
            in capsys.readouterr().err

    def test_duplicate_entrances_within_module_rejected(self, tmp_path,
                                                        capsys):
        cfg = write_config(tmp_path, BASE + modules_toml('["main", "main"]'))
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "duplicate entrance name(s) main in modules[0]" \
            in capsys.readouterr().err

    def test_duplicate_entrances_across_modules_rejected(self, tmp_path,
                                                         capsys):
        cfg = write_config(
            tmp_path, BASE + modules_toml('["a"]', "X")
            + modules_toml('["main", "a"]', "Y"))
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "duplicate entrance name(s) a across modules" \
            in capsys.readouterr().err

    def test_duplicate_module_names_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path, BASE + modules_toml('["a"]') + modules_toml('["b"]'))
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "duplicate module name(s) M" in capsys.readouterr().err

    def test_entrances_flatten_in_module_order(self, tmp_path):
        cfg = write_config(
            tmp_path, BASE + modules_toml('[" main "]', "X")
            + modules_toml('["proc", "task"]', "Y"))
        config = load_toml(cfg)
        # module order, then in-module order; names stripped
        assert config["entrances"] == ["main", "proc", "task"]
        assert [m["name"] for m in config["modules"]] == ["X", "Y"]

    def test_invalid_format_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + 'format = "pdf"\n' + ONE_MODULE)
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "invalid format" in capsys.readouterr().err

    def test_invalid_ai_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + 'ai = "yes"\n' + ONE_MODULE)
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "invalid ai" in capsys.readouterr().err

    def test_unknown_top_level_key_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + 'group_by = "file"\n'
                           + ONE_MODULE)
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "unknown key(s) group_by" in captured
        assert "'archdesign'" in captured

    def test_legacy_views_table_rejected(self, tmp_path, capsys):
        # the placeholder schema's [views] table is gone; old configs fail loud
        cfg = write_config(tmp_path, MINIMAL + "[views]\nFUNCTION = true\n")
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "unknown key(s) views" in capsys.readouterr().err

    def test_misrouted_type_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "moduledesign"\nroot_dir = "."\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "not 'archdesign'" in capsys.readouterr().err

    def test_template_round_trips(self, tmp_path):
        cfg = write_config(tmp_path, ARCHDESIGN_CONFIG_TEMPLATE)
        config = load_toml(cfg)
        assert config["type"] == "archdesign"
        assert config["modules"] == [{"name": "Main module",
                                      "entrances": ["main"]}]
        assert config["entrances"] == ["main"]
        assert config["format"] == "docx"
        assert config["ai"] == "off"


class TestStage1Extract:
    """End-to-end stage 1 through the runner: the cache is written and the
    pipeline continues through the remaining stages."""

    def _run_stage1(self, tmp_path, c_source, entrances='["main"]'):
        (tmp_path / "main.c").write_text(c_source, encoding="utf-8")
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            + modules_toml(entrances))
        archdesign.run(cfg, {})
        with open(_cache_file(str(tmp_path / "adcache")), encoding="utf-8") as f:
            return json.load(f)

    def test_writes_pruned_functions_cache(self, tmp_path):
        data = self._run_stage1(
            tmp_path,
            "void helper(int *out) { (void)out; }\n"
            "int main(void) { helper(0); return 0; }\n")
        assert set(data) == {"version", "code_stamp", "functions"}
        assert data["version"]
        assert len(data["code_stamp"]) == 64  # sha-256 hex
        by_name = {r["name"]: r for r in data["functions"]}
        assert set(by_name) == {"helper", "main"}
        record = by_name["main"]
        assert set(record) == {"name", "file", "return_type", "inputs",
                               "normalized_body", "guards", "declaration"}
        assert record["file"].endswith("main.c")
        assert record["guards"] == []
        assert record["declaration"] == "int main(void)"
        assert "helper" in record["normalized_body"]
        # no line numbers, no hashes, no calls, no called_by,
        # no conditional_macros
        for rec in data["functions"]:
            for inp in rec["inputs"]:
                assert set(inp) <= {"name", "type", "kind", "direction"}

    def test_declaration_is_the_verbatim_signature(self, tmp_path):
        data = self._run_stage1(tmp_path, """
static unsigned long
collect_data(const char *name, int count)
{
    return count;
}
void main(void) { collect_data("x", 1); }
""", entrances='["main"]')
        by_name = {r["name"]: r for r in data["functions"]}
        # storage class, return type, and parameters exactly as written,
        # including the original line break
        assert by_name["collect_data"]["declaration"] == (
            "static unsigned long\n"
            "collect_data(const char *name, int count)")
        assert by_name["main"]["declaration"] == "void main(void)"

    def test_keep_all_unions_macro_branches(self, tmp_path):
        data = self._run_stage1(tmp_path, """
void proc(void)
{
#ifdef PLATFORM_EVC
    evc_only_call();
#endif
#ifdef PLATFORM_CVC_300C
    cvc_only_call();
#endif
}
""", entrances='["proc"]')
        body = next(r["normalized_body"] for r in data["functions"]
                    if r["name"] == "proc")
        assert "evc_only_call" in body
        assert "cvc_only_call" in body

    def test_if_zero_dropped_at_extraction(self, tmp_path):
        data = self._run_stage1(tmp_path, """
void proc(void)
{
#if 0
    dead_call();
#endif
    live_call();
}
""", entrances='["proc"]')
        body = next(r["normalized_body"] for r in data["functions"]
                    if r["name"] == "proc")
        assert "dead_call" not in body
        assert "live_call" in body

    def test_variant_duplicates_keep_all_bodies_with_guards(self,
                                                            tmp_path, caplog):
        with caplog.at_level(logging.DEBUG):
            data = self._run_stage1(tmp_path, """
#ifdef PLATFORM_A
void boot(void) { a_call(); }
#endif
#ifdef PLATFORM_B
void boot(void) { b_call(); }
#endif
""", entrances='["boot"]')
        boots = [r for r in data["functions"] if r["name"] == "boot"]
        assert len(boots) == 2
        assert {tuple(r["guards"]) for r in boots} \
            == {("PLATFORM_A",), ("PLATFORM_B",)}
        bodies = {r["normalized_body"] for r in boots}
        assert any("a_call" in b for b in bodies)
        assert any("b_call" in b for b in bodies)
        # each variant is paired to its own raw definition, declaration too
        assert all(r["declaration"] == "void boot(void)" for r in boots)
        # duplicates still log — at debug level
        dupes = [r for r in caplog.records
                 if "duplicate definition" in r.getMessage()]
        assert dupes and all(r.levelno == logging.DEBUG for r in dupes)

    def test_same_guards_collapse_logs_debug(self, caplog):
        from archdesign.extract import _dedupe_identical

        rec = {"name": "boot", "file": "b.c", "guards": ["X"]}
        with caplog.at_level(logging.DEBUG, logger="archdesign.extract"):
            kept = _dedupe_identical([dict(rec), dict(rec)])
        assert len(kept) == 1
        dupes = [r for r in caplog.records
                 if "duplicate definition" in r.getMessage()]
        assert dupes and all(r.levelno == logging.DEBUG for r in dupes)

    def test_definition_guards_tagged_on_records(self, tmp_path):
        data = self._run_stage1(tmp_path, """
#ifdef PLATFORM_CVC_300C
void only_cvc(void) { cvc_call(); }
#else
void only_cvc(void) { other_call(); }
#endif
void always(void) { plain_call(); }
""", entrances='["only_cvc"]')
        by_name = {r["name"]: r for r in data["functions"]}
        assert by_name["always"]["guards"] == []
        cvcs = [r for r in data["functions"] if r["name"] == "only_cvc"]
        assert len(cvcs) == 2
        # the #else variant carries the negated arm
        assert {tuple(r["guards"]) for r in cvcs} \
            == {("PLATFORM_CVC_300C",), ("!PLATFORM_CVC_300C",)}
        bodies = {r["normalized_body"] for r in cvcs}
        assert any("cvc_call" in b for b in bodies)
        assert any("other_call" in b for b in bodies)

    def test_missing_root_dir_fails(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "nope"\n'
                           + ONE_MODULE)
        with pytest.raises(SystemExit) as exc:
            archdesign.run(cfg, {})
        assert exc.value.code == 1
        assert "root_dir does not exist" in capsys.readouterr().err

    def test_invalid_config_fails_before_pipeline(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\n')
        with pytest.raises(SystemExit) as exc:
            archdesign.run(cfg, {})
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err

    def test_default_cache_dir_used_when_unset(self, tmp_path, monkeypatch):
        (tmp_path / "main.c").write_text("int main(void) { return 0; }\n",
                                         encoding="utf-8")
        default = tmp_path / "platform-cache"
        monkeypatch.setattr(archdesign.runner, "get_default_cache_dir",
                            lambda: str(default))
        cfg = write_config(tmp_path, MINIMAL)
        archdesign.run(cfg, {})
        assert _cache_file(str(default))


class TestGuardsBodyKeyInvariant:
    """The pairing contract of stage 1: keep_all preprocessing only deletes
    conditional-directive lines (and #if 0 regions), so guards.body_key of a
    raw definition equals the parser record's normalized_body — and an
    unpairable body is a loud warning, not a silent one."""

    def test_body_key_matches_parser_record(self):
        from archdesign.guards import _function_defs, body_key, definition_guards
        from shared.parser.functions import _extract_one_function, parser, preprocess_c_code

        src = """
#ifdef PLATFORM_A
void f(void)
{
#define T 1
#ifdef PLATFORM_B
    g();
#endif
    h(T);
}
#else
void f(void) { e(); }
#endif
"""
        raw = parser.parse(bytes(src, "utf8")).root_node
        defs = _function_defs(raw, "f")
        assert len(defs) == 2
        assert [definition_guards(d) for d in defs] == \
            [["PLATFORM_A"], ["!PLATFORM_A"]]

        pre = parser.parse(bytes(preprocess_c_code(src, mode="keep_all"),
                                 "utf8")).root_node
        parsed_defs = _function_defs(pre, "f")
        assert len(parsed_defs) == 2
        for node in parsed_defs:
            rec = _extract_one_function(
                node, "f.c", {}, {"external": {}, "static": {}})[0]
            assert rec["normalized_body"] in \
                {body_key(d) for d in defs}, "record body pairs with a raw def"

    def test_if_zero_bodies_stay_pairable(self):
        from archdesign.guards import _function_defs, body_key
        from shared.parser.functions import _extract_one_function, parser, preprocess_c_code

        src = """
void f(void)
{
#if 0
    dead();
#else
    live();
#endif
}
"""
        raw = parser.parse(bytes(src, "utf8")).root_node
        pre_src = preprocess_c_code(src, mode="keep_all")
        pre = parser.parse(bytes(pre_src, "utf8")).root_node
        rec = _extract_one_function(
            _function_defs(pre, "f")[0], "f.c", {},
            {"external": {}, "static": {}})[0]
        assert rec["normalized_body"] == body_key(_function_defs(raw, "f")[0])
        assert "dead" not in rec["normalized_body"]
        assert "dead" not in body_key(_function_defs(raw, "f")[0])

    def test_dangling_if_over_else_stays_pairable(self):
        # tree-sitter grips the ``#else`` line into a dangling statement's
        # ERROR region (no ``preproc_else`` node) — the raw body then holds
        # the directive as a live token, and only a line-level preprocess
        # pass deletes what ``keep_all`` deleted in the parsed text.
        from archdesign.guards import _function_defs, body_key
        from shared.parser.functions import _extract_one_function, parser, preprocess_c_code

        src = """
void f(void)
{
    if (g1());
#ifdef DEBUG_X
    if (1)
#else
    if (h() == 2)
#endif
    {
        inner();
    }
}
"""
        raw = parser.parse(bytes(src, "utf8")).root_node
        pre = parser.parse(bytes(preprocess_c_code(src, mode="keep_all"),
                                 "utf8")).root_node
        rec = _extract_one_function(
            _function_defs(pre, "f")[0], "f.c", {},
            {"external": {}, "static": {}})[0]
        key = body_key(_function_defs(raw, "f")[0])
        assert rec["normalized_body"] == key
        assert "#else" not in key

    def test_def_swallowing_next_function_stays_pairable(self):
        # a statement-level ``#ifndef`` region can make the raw parse close
        # the definition late — swallowing the following function's head —
        # while the preprocessed text parses normally. Pairing the bodies is
        # still exact because both sides run through the same line pass.
        from archdesign.guards import _function_defs, body_key
        from shared.parser.functions import _extract_one_function, parser, preprocess_c_code

        src = """
void f(int *out)
{
\tif (a())
\t{
\t\tb();
\t}
#ifndef PLATFORM_EVC
\t\tif (c() == 0)
\t\t{
\t\t\t*out = d();
\t\t}
#endif
#ifndef WIN32
\t#ifdef PLATFORM_CVC
\t\tAPI_Printf("[F]ERROR:%d  %d", e, e2, 0, 0, 0, 0);
\t#endif
#endif
\t\t*out = CONF_error_code;
}

static void g(int *dp)
{
\tint index = 0;
\twhile (index < 9)
\t{
\t\tif (h(dp))
\t\t{
\t\t\tint temp = index + 4;
\t\t\tindex = temp;
\t\t}
\t}
}
"""
        raw = parser.parse(bytes(src, "utf8")).root_node
        pre = parser.parse(bytes(preprocess_c_code(src, mode="keep_all"),
                                 "utf8")).root_node
        rec = _extract_one_function(
            _function_defs(pre, "f")[0], "f.c", {},
            {"external": {}, "static": {}})[0]
        key = body_key(_function_defs(raw, "f")[0])
        assert rec["normalized_body"] == key


class TestValidateEntrances:
    RECORDS = [{"name": "main", "file": "a.c"},
               {"name": "input_process", "file": "b.c"}]

    def test_all_resolved_passes_silently(self, caplog):
        with caplog.at_level(logging.WARNING):
            validate_entrances(["main", "input_process"], self.RECORDS,
                               "cfg.toml")
        assert caplog.text == ""

    def test_missing_fails_hard_with_suggestion(self, capsys):
        with pytest.raises(SystemExit) as exc:
            validate_entrances(["iput_process"], self.RECORDS, "cfg.toml")
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert 'entrance "iput_process" not found in the tree' in captured
        assert "input_process" in captured  # did-you-mean hint

    def test_ambiguous_name_fails(self, capsys):
        records = [{"name": "init", "file": "a.c"}, {"name": "init", "file": "b.c"}]
        with pytest.raises(SystemExit) as exc:
            validate_entrances(["init"], records, "cfg.toml")
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "ambiguous" in captured
        assert "a.c" in captured and "b.c" in captured

    def test_unresolved_entrance_aborts_before_analysis(self, tmp_path, capsys):
        (tmp_path / "main.c").write_text("int main(void) { return 0; }\n",
                                         encoding="utf-8")
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "."\n'
                           'cache_dir = "adcache"\n' + modules_toml('["ghost"]'))
        with pytest.raises(SystemExit) as exc:
            archdesign.run(cfg, {})
        assert exc.value.code == 1
        assert 'entrance "ghost" not found in the tree' in capsys.readouterr().err
        # strict UX: stage 1 finished, stage 2 never started — no partial cache
        names = [e.name for e in os.scandir(str(tmp_path / "adcache"))]
        assert any("_functions.json" in n for n in names)
        assert not any("_fathers.json" in n for n in names)


def _stage2(tmp_path, files: dict[str, str],
            entrances: str = '["main"]') -> dict:
    """Run the archdesign pipeline over *files*, return the fathers cache."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    cfg = write_config(
        tmp_path,
        'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
        + modules_toml(entrances))
    archdesign.run(cfg, {})
    with open(_cache_file(str(tmp_path / "adcache"), "fathers"),
              encoding="utf-8") as f:
        return json.load(f)


class TestStage2Callsites:
    """Call-site analysis end to end through the runner: fathers.json rows."""

    def _stage2(self, tmp_path, files: dict[str, str],
                entrances: str = '["main"]') -> dict:
        return _stage2(tmp_path, files, entrances)

    def test_condition_kinds(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": """
void main(void)
{
    plain_call();
#ifdef PLATFORM_EVC
    evc_call();
#endif
#ifndef NO_LOG
    logged_call();
#else
    quiet_call();
#endif
}
""",
            "sons.c": "void plain_call(void){} void evc_call(void){} "
                      "void logged_call(void){} void quiet_call(void){}\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["plain_call", "evc_call",
                                            "logged_call", "quiet_call"]
        assert rows[0]["condition"] == {"guards": [], "arms": []}
        assert rows[1]["condition"] == {"guards": ["PLATFORM_EVC"],
                                        "arms": []}
        assert rows[2]["condition"] == {"guards": ["!NO_LOG"], "arms": []}
        assert rows[3]["condition"] == {"guards": ["NO_LOG"], "arms": []}

    def test_elif_chain_records_negated_earlier_arms(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": """
void main(void)
{
#ifdef PLATFORM_EVC
    evc();
#elif FEATURE_X
    varx();
#else
    fallback();
#endif
}
""",
            "sons.c": "void evc(void){} void varx(void){} void fallback(void){}\n",
        })
        guards = [r["condition"]["guards"]
                  for r in data["fathers"][0]["call_sites"]]
        assert guards == [["PLATFORM_EVC"],
                          ["!PLATFORM_EVC", "FEATURE_X"],
                          ["!PLATFORM_EVC", "!FEATURE_X"]]

    def test_multi_elif_and_complex_text(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": """
void main(void)
{
#if defined(A) && !defined(B)
    first();
#elif C2
    second();
#elif C3
    third();
#else
    last();
#endif
}
""",
            "sons.c": "void first(void){} void second(void){} "
                      "void third(void){} void last(void){}\n",
        })
        guards = [r["condition"]["guards"]
                  for r in data["fathers"][0]["call_sites"]]
        assert len(guards) == 4
        assert guards[0] == ["defined(A) && !defined(B)"]
        # negation of a complex arm wraps: "!(defined(A) && !defined(B))"
        assert guards[1] == ["!(defined(A) && !defined(B))", "C2"]
        assert guards[2] == ["!(defined(A) && !defined(B))", "!C2", "C3"]
        assert guards[3] == ["!(defined(A) && !defined(B))", "!C2", "!C3"]

    def test_nesting_outermost_first(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": """
#ifdef WRAP
void main(void)
{
#ifdef INNER
    deep();
#endif
    shallow();
}
#endif
""",
            "sons.c": "void deep(void){} void shallow(void){}\n",
        })
        guards = [r["condition"]["guards"]
                  for r in data["fathers"][0]["call_sites"]]
        assert guards == [["WRAP", "INNER"], ["WRAP"]]

    def test_occurrences_and_order(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": "void main(void){ one(); two(); one(); }\n",
            "sons.c": "void one(void){} void two(void){}\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["one", "two", "one"]

    def test_variant_fathers_all_walked_in_file_order(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": """
#ifdef PLAT_A
void main(void) { a_side(); }
#endif
#ifdef PLAT_B
void main(void) { b_side(); }
#endif
""",
            "sons.c": "void a_side(void){} void b_side(void){}\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["a_side", "b_side"]
        assert rows[0]["condition"] == {"guards": ["PLAT_A"], "arms": []}
        assert rows[1]["condition"] == {"guards": ["PLAT_B"], "arms": []}

    def test_baseline_and_external_sons(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": "void main(void){ char d[8], s[8]; "
                      "memcpy(d, s, 8); ghost(); }\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["ghost"]  # memcpy never a row
        assert rows[0]["file"] is None               # external, kept as a row

    def test_son_resolution_prefers_father_file(self, tmp_path):
        data = self._stage2(tmp_path, {
            "main.c": "static void shared(void){} "
                      "void main(void){ shared(); other(); }\n",
            "other.c": "void shared(void){} void other(void){}\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert rows[0]["file"].endswith("main.c")   # static shadow wins
        assert rows[1]["file"].endswith("other.c")  # unique match

    def test_multi_file_son_rows_one_per_candidate(self, tmp_path):
        """A son defined in several TUs (per-platform implementations) is
        not external: the occurrence yields one row per file, sorted, each
        carrying the occurrence's own condition — never a null."""
        data = self._stage2(tmp_path, {
            "main.c": """
void main(void)
{
#ifdef ZONE
    dup();
#endif
}
""",
            "z_b_dup.c": "#ifdef PLAT_B\nvoid dup(void){}\n#endif\n",
            "a_c_dup.c": "#ifdef PLAT_A\nvoid dup(void){}\n#endif\n",
        })
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["dup", "dup"]
        assert [os.path.basename(r["file"]) for r in rows] == \
            ["a_c_dup.c", "z_b_dup.c"]              # sorted, one per file
        assert rows[0]["file"] != rows[1]["file"]
        # both rows carry the call site's condition, not the definitions'
        for row in rows:
            assert row["condition"] == {"guards": ["ZONE"], "arms": []}

    def test_fathers_shape_and_order(self, tmp_path):
        (tmp_path / "second.c").write_text("int run(void){ return 0; }\n",
                                           encoding="utf-8")
        data = self._stage2(tmp_path, {
            "main.c": "void main(void){ }\n",
        }, entrances='["run", "main"]')
        assert set(data) == {"version", "code_stamp", "entrances", "fathers"}
        assert data["entrances"] == ["run", "main"]
        assert [f["name"] for f in data["fathers"]] == ["run", "main"]
        for father in data["fathers"]:
            assert set(father) == {"name", "file", "call_sites", "callers"}
            assert os.path.isabs(father["file"])

    def test_callers_are_deduped_name_lists(self, tmp_path):
        data = self._stage2(tmp_path, {
            "proc.c": "void proc(void){ helper(); }\n"
                      "void helper(void){}\nvoid solo(void){}\n",
            "task1.c": "void task(void){ proc(); proc(); } "
                       "void other(void){ proc(); }\n",
            "task2.c": "void late(void){ proc(); }\n",
        }, entrances='["proc", "solo"]')
        by_name = {f["name"]: f for f in data["fathers"]}
        # unique names, first appearance over the sorted-file walk; the
        # double call inside task() collapses, helper (not an entrance)
        # never appears
        assert by_name["proc"]["callers"] == ["task", "other", "late"]
        assert by_name["solo"]["callers"] == []   # nobody calls him

    def test_callers_ignore_commented_and_ungated_noise(self, tmp_path):
        data = self._stage2(tmp_path, {
            "proc.c": "#ifdef ZONE\nvoid proc(void){}\n#endif\n",
            "task.c": """
void task(void)
{
    // proc();   <- commented out, invisible
    if (flag)
#ifdef WRAP
        proc();
#endif
}
""",
            "main.c": "int main(void){ return 0; }\n",
        }, entrances='["proc"]')
        by_name = {f["name"]: f for f in data["fathers"]}
        # names only: the guard wrapping the call is not recorded here
        assert by_name["proc"]["callers"] == ["task"]


class TestStage2xArms:
    """Stage 2.x: runtime arms — if / loop / switch containment."""

    def test_if_then_else_chain(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    if (mode == RUN)
        run_proc();
    else if (mode == INIT)
        init_proc();
    else
        idle_proc();
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["run_proc", "init_proc",
                                            "idle_proc"]
        assert rows[0]["condition"]["arms"] == [
            {"kind": "if", "text": "mode == RUN"}]
        assert rows[1]["condition"]["arms"] == [
            {"kind": "if", "text": "!(mode == RUN)"},
            {"kind": "if", "text": "mode == INIT"}]
        assert rows[2]["condition"]["arms"] == [
            {"kind": "if", "text": "!(mode == RUN)"},
            {"kind": "if", "text": "!(mode == INIT)"}]

    def test_call_in_if_test_never_gates_itself(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    if (check_crc())
        parse();
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["check_crc", "parse"]
        assert rows[0]["condition"]["arms"] == []
        assert rows[1]["condition"]["arms"] == [
            {"kind": "if", "text": "check_crc()"}]

    def test_short_circuit_and_ternary_never_contribute(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    if (link_up() && crc_ok())
        handle();
    pick() ? yes_run() : no_run();
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["link_up", "crc_ok", "handle",
                                            "pick", "yes_run", "no_run"]
        for row in rows[:2] + rows[3:]:
            assert row["condition"]["arms"] == []
        assert rows[2]["condition"]["arms"] == [
            {"kind": "if", "text": "link_up() && crc_ok()"}]

    def test_loop_headers_verbatim(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    int i, n;
    while (poll())
        dispatch();
    for (i = 0; i < n; i++)
        handle();
    do
        kick();
    while (again());
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert [r["son"] for r in rows] == ["poll", "dispatch", "handle",
                                            "kick", "again"]
        while_entry = {"kind": "loop", "text": "while (poll())"}
        assert rows[0]["condition"]["arms"] == [while_entry]
        assert rows[1]["condition"]["arms"] == [while_entry]
        assert rows[2]["condition"]["arms"] == [
            {"kind": "loop", "text": "for (i = 0; i < n; i++)"}]
        do_entry = {"kind": "loop", "text": "while (again())"}
        assert rows[3]["condition"]["arms"] == [do_entry]
        assert rows[4]["condition"]["arms"] == [do_entry]

    def test_nested_loops_outermost_first(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    int i;
    for (i = 0; i < 3; i++)
        while (more())
            step();
}
"""})
        rows = data["fathers"][0]["call_sites"]
        arms = rows[1]["condition"]["arms"]  # step
        assert arms == [
            {"kind": "loop", "text": "for (i = 0; i < 3; i++)"},
            {"kind": "loop", "text": "while (more())"}]

    def test_switch_labels_stack_and_default_lists_all(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    switch (msg_type)
    {
    case MSG_ACK:
        ack_proc();
        break;
    case MSG_NACK:
    case MSG_ERR:
        nack_proc();
        break;
    default:
        unknown_proc();
    }
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert rows[0]["condition"]["arms"] == [
            {"kind": "case", "switch": "msg_type", "arm": ["MSG_ACK"]}]
        assert rows[1]["condition"]["arms"] == [
            {"kind": "case", "switch": "msg_type",
             "arm": ["MSG_NACK", "MSG_ERR"]}]
        assert rows[2]["condition"]["arms"] == [
            {"kind": "default", "switch": "msg_type",
             "arm": ["MSG_ACK", "MSG_NACK", "MSG_ERR"]}]

    def test_default_lists_guarded_labels_lexically(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    switch (s)
    {
    case A:
        fa();
        break;
#ifdef PLAT_X
    case B:
        fb();
        break;
#endif
    default:
        fd();
    }
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert rows[1]["condition"] == {
            "guards": ["PLAT_X"],
            "arms": [{"kind": "case", "switch": "s", "arm": ["B"]}]}
        assert rows[2]["condition"] == {
            "guards": [],
            "arms": [{"kind": "default", "switch": "s",
                      "arm": ["A", "B"]}]}

    def test_constructs_nest_outermost_first(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    int i;
    for (i = 0; i < 3; i++)
        switch (cmd[i])
        {
        case GO:
            if (ok())
                run();
            break;
        }
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert rows[-1]["son"] == "run"
        assert rows[-1]["condition"]["arms"] == [
            {"kind": "loop", "text": "for (i = 0; i < 3; i++)"},
            {"kind": "case", "switch": "cmd[i]", "arm": ["GO"]},
            {"kind": "if", "text": "ok()"}]

    def test_guards_and_arms_together(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
#ifdef PLATFORM_EVC
    if (ready())
        go();
#endif
}
"""})
        rows = data["fathers"][0]["call_sites"]
        assert rows[0]["son"] == "ready"
        assert rows[0]["condition"] == {"guards": ["PLATFORM_EVC"],
                                        "arms": []}
        assert rows[1]["son"] == "go"
        assert rows[1]["condition"] == {
            "guards": ["PLATFORM_EVC"],
            "arms": [{"kind": "if", "text": "ready()"}]}

    def test_condition_carries_both_keys_everywhere(self, tmp_path):
        data = _stage2(tmp_path, {"main.c": """
void main(void)
{
    plain();
}
"""})
        row = data["fathers"][0]["call_sites"][0]
        assert row["condition"] == {"guards": [], "arms": []}


class TestStage1DescriptionCarry:
    """Stage 1's graft: ``ai_desc`` rides a rewrite only on body-text
    equality — identity ``(name, file, guards)`` first, then equal body
    within one ``(name, file)``; an input description additionally needs an
    unchanged identity tuple. Absence is staleness."""

    @staticmethod
    def _input(name="x", type_="int", direction="in", desc=None):
        inp = {"name": name, "type": type_, "kind": "parameter",
               "direction": direction}
        if desc is not None:
            inp["ai_desc"] = desc
        return inp

    @classmethod
    def _rec(cls, name="f", file="a.c", guards=None, body="body", desc=None,
             inputs=None):
        rec = {"name": name, "file": file, "return_type": "void",
               "inputs": inputs if inputs is not None else [],
               "normalized_body": body,
               "guards": guards if guards is not None else []}
        if desc is not None:
            rec["ai_desc"] = desc
        return rec

    def _carry(self, previous):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec()]
        _carry_descriptions(fresh, previous)
        return fresh[0]

    def test_identity_carries(self):
        got = self._carry([self._rec(desc="读取报文")])
        assert got["ai_desc"] == "读取报文"

    def test_changed_body_drops(self):
        got = self._carry([self._rec(body="old", desc="旧描述")])
        assert "ai_desc" not in got

    def test_guard_drift_carries_on_equal_body(self):
        got = self._carry(
            [self._rec(guards=["PLATFORM_A"], desc="打包输出")])
        assert got["ai_desc"] == "打包输出"

    def test_equal_body_in_another_file_never_carries(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(file="b.c")]
        _carry_descriptions(fresh, [self._rec(file="a.c", desc="跨文件")])
        assert "ai_desc" not in fresh[0]

    def test_first_scan_order_old_wins_tie(self):
        got = self._carry([
            self._rec(guards=["A"], desc="第一"),
            self._rec(guards=["B"], desc="第二")])
        assert got["ai_desc"] == "第一"

    def test_empty_body_never_matches(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(body="")]
        _carry_descriptions(fresh, [self._rec(body="", desc="空体")])
        assert "ai_desc" not in fresh[0]

    def test_blank_description_is_not_a_description(self):
        got = self._carry([self._rec(desc="   ")])
        assert "ai_desc" not in got

    # ── the input layer ─────────────────────────────────────────────

    def test_input_description_carries_on_same_identity(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(inputs=[self._input()])]
        _carry_descriptions(
            fresh, [self._rec(inputs=[self._input(desc="输入值")])])
        assert fresh[0]["inputs"][0]["ai_desc"] == "输入值"

    def test_input_description_drops_on_type_change_but_summary_rides(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(
            desc=None, inputs=[self._input(type_="unsigned")])]
        _carry_descriptions(
            fresh,
            [self._rec(desc="摘要",
                       inputs=[self._input(type_="int", desc="输入值")])])
        assert fresh[0]["ai_desc"] == "摘要"
        assert "ai_desc" not in fresh[0]["inputs"][0]

    def test_input_description_drops_on_direction_change(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(inputs=[self._input(direction="in out")])]
        _carry_descriptions(
            fresh, [self._rec(inputs=[self._input(desc="输入值")])])
        assert "ai_desc" not in fresh[0]["inputs"][0]

    def test_input_description_drops_with_a_changed_body(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(body="new", inputs=[self._input()])]
        _carry_descriptions(
            fresh, [self._rec(body="old",
                              inputs=[self._input(desc="输入值")])])
        assert "ai_desc" not in fresh[0]["inputs"][0]

    def test_input_descriptions_match_by_identity_not_position(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(inputs=[self._input(name="b"),
                                   self._input(name="a")])]
        _carry_descriptions(
            fresh, [self._rec(inputs=[
                self._input(name="a", desc="描述A"),
                self._input(name="b", desc="描述B")])])
        by_name = {i["name"]: i for i in fresh[0]["inputs"]}
        assert by_name["a"]["ai_desc"] == "描述A"
        assert by_name["b"]["ai_desc"] == "描述B"

    def test_input_descriptions_carry_without_a_record_summary(self):
        # the previous record may hold input text while its summary call
        # failed — the graft indexes every record with a body, not only
        # described ones
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(inputs=[self._input()])]
        _carry_descriptions(
            fresh, [self._rec(inputs=[self._input(desc="输入值")])])
        assert "ai_desc" not in fresh[0]
        assert fresh[0]["inputs"][0]["ai_desc"] == "输入值"

    def test_duplicate_identities_pair_descriptions_in_order(self):
        from archdesign.extract import _carry_descriptions
        fresh = [self._rec(inputs=[self._input(), self._input()])]
        _carry_descriptions(
            fresh, [self._rec(inputs=[self._input(desc="第一"),
                                      self._input(desc="第二")])])
        assert [i["ai_desc"] for i in fresh[0]["inputs"]] == ["第一", "第二"]

    def test_input_carry_end_to_end(self, tmp_path):
        from archdesign.extract import run_extract
        src = tmp_path / "a.c"
        src.write_text("int g_state;\n"
                       "void f(int x) { g_state = x; }\n"
                       "void main(void) { f(1); }\n", encoding="utf-8")
        cache = str(tmp_path / "adc")
        run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        path = _cache_file(cache)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        record = next(r for r in data["functions"] if r["name"] == "f")
        record["ai_desc"] = "写入状态"
        for inp in record["inputs"]:
            inp["ai_desc"] = f"描述{inp['name']}"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        record = next(r for r in records if r["name"] == "f")
        assert record["ai_desc"] == "写入状态"
        assert {i["name"]: i["ai_desc"] for i in record["inputs"]} \
            == {"x": "描述x", "g_state": "描述g_state"}

        # a signature edit leaves the body identical: the summary and the
        # untouched input ride, the changed input's text is dropped
        src.write_text("int g_state;\n"
                       "void f(unsigned x) { g_state = x; }\n"
                       "void main(void) { f(1); }\n", encoding="utf-8")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        record = next(r for r in records if r["name"] == "f")
        assert record["ai_desc"] == "写入状态"
        by_name = {i["name"]: i for i in record["inputs"]}
        assert "ai_desc" not in by_name["x"]
        assert by_name["g_state"]["ai_desc"] == "描述g_state"

    def test_rewrite_end_to_end(self, tmp_path):
        from archdesign.extract import run_extract
        src = tmp_path / "a.c"
        src.write_text("void f(void) { old_call(); }\n"
                       "void main(void) { f(); }\n", encoding="utf-8")
        cache = str(tmp_path / "adc")
        run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        path = _cache_file(cache)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        next(r for r in data["functions"]
             if r["name"] == "f")["ai_desc"] = "调用旧接口"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        assert next(r for r in records
                    if r["name"] == "f")["ai_desc"] == "调用旧接口"
        # a body edit drops it: absence is the retry queue
        src.write_text("void f(void) { new_call(); }\n"
                       "void main(void) { f(); }\n", encoding="utf-8")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        assert "ai_desc" not in next(r for r in records if r["name"] == "f")

    def test_corrupt_previous_cache_fails(self, tmp_path, capsys):
        from archdesign.extract import run_extract
        (tmp_path / "a.c").write_text("void main(void) {}\n", encoding="utf-8")
        cache = str(tmp_path / "adc")
        run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        with open(_cache_file(cache), "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        with pytest.raises(SystemExit) as exc:
            run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        assert exc.value.code == 1
        assert "corrupt archdesign functions cache" in capsys.readouterr().err


class TestStage3Enrich:
    """Stage 3: son∪father scope, raw-tree body, absence-is-retry, one writer."""

    SRC = (
        "void son_a(void) { read_tiu( msg ); }\n"
        "#ifdef PLAT_A\n"
        "void son_b(void) { a_pack( out ); }\n"
        "#endif\n"
        "#ifdef PLAT_B\n"
        "void son_b(void) { b_pack( out ); }\n"
        "#endif\n"
        "int untouched(void) { no_caller(); }\n"
        "void main(void) { son_a(); son_b(); unknown_ext(); }\n"
    )

    def _prepare(self, tmp_path):
        from archdesign.callsites import run_callsites
        from archdesign.extract import run_extract
        (tmp_path / "main.c").write_text(self.SRC, encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["main"], records, cache, "s1")
        return records, fathers, cache

    def _enrich(self, tmp_path, monkeypatch, response="描述", ai="on"):
        from archdesign.enrich import run_enrich
        calls = []

        def fake(prompt):
            calls.append(prompt)
            return response(prompt) if callable(response) else response
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config", fake)
        records, fathers, cache = self._prepare(tmp_path)
        out = run_enrich(records, fathers, str(tmp_path), cache, ai, "s1")
        return out, calls, cache

    def test_ai_off_skips_the_stage_entirely(self, tmp_path, monkeypatch):
        out, calls, cache = self._enrich(tmp_path, monkeypatch, ai="off")
        assert calls == []
        assert all("ai_desc" not in r for r in out)
        with open(_cache_file(cache), encoding="utf-8") as fh:
            assert json.load(fh)["functions"] == out

    def test_scope_is_sons_and_fathers(self, tmp_path, monkeypatch,
                                       caplog):
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            out, calls, _cache = self._enrich(tmp_path, monkeypatch)
        # a perfect run: one INFO summary, no failure lines
        summaries = [r.getMessage() for r in caplog.records
                     if "described 4/4 function records" in r.getMessage()]
        assert len(summaries) == 1
        assert not any("retry" in m for m in summaries)
        # son_a once, each son_b variant once, the entrance once; the
        # uncalled function and the external son are never paid for
        assert len(calls) == 4
        assert not any("函数名：untouched" in p for p in calls)
        assert not any("函数名：unknown_ext" in p for p in calls)
        by_name = {(r["name"], tuple(r["guards"])): r for r in out}
        assert by_name[("son_a", ())]["ai_desc"] == "描述"
        assert by_name[("son_b", ("PLAT_A",))]["ai_desc"] == "描述"
        assert by_name[("son_b", ("PLAT_B",))]["ai_desc"] == "描述"
        assert by_name[("main", ())]["ai_desc"] == "描述"
        assert "ai_desc" not in by_name[("untouched", ())]
        # the stance follows the role: a son is described from the caller's
        # perspective, a father as the entry function it is
        son_prompt = next(p for p in calls if "函数名：son_a" in p)
        father_prompt = next(p for p in calls if "函数名：main" in p)
        assert "调用方" in son_prompt
        assert "入口函数" in father_prompt

    def test_a_son_father_is_described_once_from_the_caller_side(
            self, tmp_path, monkeypatch):
        from archdesign.callsites import run_callsites
        from archdesign.enrich import run_enrich
        from archdesign.extract import run_extract
        (tmp_path / "main.c").write_text(
            "void son(void) { work(); }\nvoid work(void) {}\n"
            "void main(void) { son(); }\n", encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["main", "son"],
                              "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["main", "son"], records,
                                cache, "s1")
        calls = []
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: calls.append(p) or "描述")
        out = run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        # son is both a listed father and main's son: one call, son stance
        son_prompts = [p for p in calls if "函数名：son" in p]
        assert len(son_prompts) == 1
        assert "调用方" in son_prompts[0]
        assert next(r for r in out if r["name"] == "son")["ai_desc"] == "描述"

    def test_existing_descriptions_are_never_re_described(
            self, tmp_path, monkeypatch):
        from archdesign.enrich import run_enrich
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: "新")
        records, fathers, cache = self._prepare(tmp_path)
        next(r for r in records
             if r["name"] == "son_a")["ai_desc"] = "已有"
        out = run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        by_name = {(r["name"], tuple(r["guards"])): r for r in out}
        assert by_name[("son_a", ())]["ai_desc"] == "已有"
        assert by_name[("son_b", ("PLAT_A",))]["ai_desc"] == "新"

    def test_failure_leaves_the_field_absent(self, tmp_path, monkeypatch,
                                             caplog):
        from shared.ai import AI_FAILED
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            out, calls, _cache = self._enrich(
                tmp_path, monkeypatch, response=AI_FAILED)
        assert len(calls) == 4
        assert all("ai_desc" not in r for r in out)
        # every failure speaks at INFO: the name and file
        failures = [r.getMessage() for r in caplog.records
                    if "ai call failed" in r.getMessage()]
        assert len(failures) == 4
        assert any("son_a in" in m for m in failures)
        summary = [r.getMessage() for r in caplog.records
                   if "described 0/4" in r.getMessage()]
        assert summary and "4 will retry next run" in summary[0]

    def test_summary_counts_only_real_failures(self, tmp_path, monkeypatch,
                                               caplog):
        from shared.ai import AI_FAILED

        def half(prompt):
            return "答" if "函数名：son_a" in prompt else AI_FAILED
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config", half)
        from archdesign.enrich import run_enrich
        records, fathers, cache = self._prepare(tmp_path)
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        summaries = [r.getMessage() for r in caplog.records
                     if "function records" in r.getMessage()
                     and "interrupted" not in r.getMessage()]
        assert any("described 1/4 function records — 3 will retry next run"
                   in m for m in summaries)
        # the described son is never named as a failure
        assert not [r for r in caplog.records
                    if "son_a in" in r.getMessage()]

    def test_empty_response_leaves_the_field_absent(
            self, tmp_path, monkeypatch):
        out, _calls, _cache = self._enrich(tmp_path, monkeypatch,
                                           response="   ")
        assert all("ai_desc" not in r for r in out)

    def test_response_whitespace_collapses(self, tmp_path, monkeypatch):
        out, _calls, _cache = self._enrich(
            tmp_path, monkeypatch, response=" 打包\n 报文 ")
        assert next(r for r in out if r["name"] == "son_a")["ai_desc"] \
            == "打包 报文"

    def test_prompt_asks_in_chinese_under_20_chars(
            self, tmp_path, monkeypatch):
        _out, calls, _cache = self._enrich(tmp_path, monkeypatch)
        assert all("不超过20个字" in p for p in calls)
        assert any("函数名：son_a" in p for p in calls)

    def test_prompt_body_is_the_readable_raw_body(
            self, tmp_path, monkeypatch):
        _out, calls, _cache = self._enrich(tmp_path, monkeypatch)
        joined = "\n".join(calls)
        # normalized_body is "read_tiu(msg);" — raw spacing proves the
        # body came from the raw tree, not the cache text
        assert "read_tiu( msg )" in joined
        assert "a_pack( out )" in joined
        assert "b_pack( out )" in joined

    def test_prompt_body_is_truncated(self, tmp_path, monkeypatch):
        from archdesign.callsites import run_callsites
        from archdesign.enrich import run_enrich
        from archdesign.extract import run_extract
        padding = "".join(f"    pad{ i }();\n" for i in range(400))
        (tmp_path / "main.c").write_text(
            f"void fat(void) {{\n{padding}    tail_marker();\n}}\n"
            "void main(void) { fat(); }\n", encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["main"], records, cache, "s1")
        calls = []
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: calls.append(p) or "描述")
        run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        fat_prompt = next(p for p in calls if "函数名：fat" in p)
        assert "pad0();" in fat_prompt
        assert "tail_marker" not in fat_prompt

    def test_responses_persist_as_they_land(self, tmp_path, monkeypatch):
        from archdesign.enrich import run_enrich
        calls = []

        def flaky(prompt):
            calls.append(prompt)
            if len(calls) == 2:
                raise RuntimeError("connection dropped")
            return "答"
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config", flaky)
        records, fathers, cache = self._prepare(tmp_path)
        with pytest.raises(RuntimeError):
            run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        # the first response reached disk before the run died; the next
        # run grafts it and pays only for the rest
        with open(_cache_file(cache), encoding="utf-8") as fh:
            saved = json.load(fh)["functions"]
        assert sum(1 for r in saved if r.get("ai_desc") == "答") == 1

    def test_keyboard_interrupt_keeps_saved_work_and_reports(
            self, tmp_path, monkeypatch, caplog):
        from archdesign.enrich import run_enrich
        calls = []

        def interrupted(prompt):
            calls.append(prompt)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return "答"
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            interrupted)
        records, fathers, cache = self._prepare(tmp_path)
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            with pytest.raises(KeyboardInterrupt):
                run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        with open(_cache_file(cache), encoding="utf-8") as fh:
            saved = json.load(fh)["functions"]
        assert sum(1 for r in saved if r.get("ai_desc") == "答") == 1
        reports = [r.getMessage() for r in caplog.records
                   if "interrupted" in r.getMessage()]
        assert reports and "saved" in reports[0]

    def test_written_equals_returned(self, tmp_path, monkeypatch):
        out, _calls, cache = self._enrich(tmp_path, monkeypatch)
        with open(_cache_file(cache), encoding="utf-8") as fh:
            assert json.load(fh)["functions"] == out


class TestStage3InputDescriptions:
    """Per-input ``ai_desc`` for configured fathers: one call per
    undescribed input entry, never for a son's inputs, raw-tree body."""

    SRC = (
        "int g_state;\n"
        "void helper(int y) { (void)y; }\n"
        "void entry(int x) { g_state = x; helper(x); }\n"
        "void main(void) { entry(1); }\n"
    )

    def _prepare(self, tmp_path):
        from archdesign.callsites import run_callsites
        from archdesign.extract import run_extract
        (tmp_path / "main.c").write_text(self.SRC, encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["entry"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["entry"], records, cache, "s1")
        return records, fathers, cache

    def _enrich(self, tmp_path, monkeypatch, response="描述", ai="on"):
        from archdesign.enrich import run_enrich
        calls = []

        def fake(prompt):
            calls.append(prompt)
            return response(prompt) if callable(response) else response
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config", fake)
        records, fathers, cache = self._prepare(tmp_path)
        out = run_enrich(records, fathers, str(tmp_path), cache, ai, "s1")
        return out, calls, cache

    def test_father_inputs_get_described_sons_do_not(
            self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            out, calls, _cache = self._enrich(tmp_path, monkeypatch)
        # summaries: helper (son) + entry (father); inputs: entry's x, g_state
        assert len(calls) == 4
        input_prompts = [p for p in calls if "待描述的输入" in p]
        assert len(input_prompts) == 2
        assert any("名称：x" in p for p in input_prompts)
        assert any("名称：g_state" in p for p in input_prompts)
        # a son's inputs are never described, and main is neither son nor father
        assert not any("名称：y" in p for p in input_prompts)
        assert not any("函数名：main" in p for p in calls)
        by_name = {r["name"]: r for r in out}
        assert by_name["entry"]["ai_desc"] == "描述"
        entry_inputs = {i["name"]: i for i in by_name["entry"]["inputs"]}
        assert entry_inputs["x"]["ai_desc"] == "描述"
        assert entry_inputs["g_state"]["ai_desc"] == "描述"
        assert "ai_desc" not in by_name["helper"]["inputs"][0]
        messages = [r.getMessage() for r in caplog.records]
        assert any("described 2/2 function records" in m for m in messages)
        assert any("described 2/2 input descriptions" in m for m in messages)

    def test_input_prompt_asks_in_chinese_with_the_raw_body(
            self, tmp_path, monkeypatch):
        _out, calls, _cache = self._enrich(tmp_path, monkeypatch)
        input_prompts = [p for p in calls if "待描述的输入" in p]
        assert all("不超过20个字" in p for p in input_prompts)
        # raw spacing proves the body came from the raw tree, not the cache
        assert all("g_state = x;" in p for p in input_prompts)

    def test_input_failure_leaves_only_that_field_absent(
            self, tmp_path, monkeypatch, caplog):
        from archdesign.enrich import run_enrich
        from shared.ai import AI_FAILED

        def fail_inputs(prompt):
            return AI_FAILED if "待描述的输入" in prompt else "摘要"
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            fail_inputs)
        records, fathers, cache = self._prepare(tmp_path)
        with caplog.at_level(logging.INFO, logger="archdesign.enrich"):
            run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        by_name = {r["name"]: r for r in records}
        assert by_name["entry"]["ai_desc"] == "摘要"
        assert all("ai_desc" not in i for i in by_name["entry"]["inputs"])
        messages = [r.getMessage() for r in caplog.records]
        assert any("entry input x in" in m for m in messages)
        assert any("described 0/2 input descriptions — 2 will retry next run"
                   in m for m in messages)

    def test_existing_input_descriptions_are_never_re_described(
            self, tmp_path, monkeypatch):
        from archdesign.enrich import run_enrich
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: "新")
        records, fathers, cache = self._prepare(tmp_path)
        entry = next(r for r in records if r["name"] == "entry")
        next(i for i in entry["inputs"] if i["name"] == "x")["ai_desc"] = "已有"
        out = run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        entry = next(r for r in out if r["name"] == "entry")
        by_name = {i["name"]: i for i in entry["inputs"]}
        assert by_name["x"]["ai_desc"] == "已有"
        assert by_name["g_state"]["ai_desc"] == "新"

    def test_body_change_repays_only_that_fathers_fields(
            self, tmp_path, monkeypatch):
        from archdesign.callsites import run_callsites
        from archdesign.enrich import run_enrich
        from archdesign.extract import run_extract
        src = tmp_path / "main.c"
        src.write_text(self.SRC, encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["entry"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["entry"], records, cache, "s1")
        calls = []
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: calls.append(p) or "描述")
        run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        assert len(calls) == 4

        # edit only entry's body; helper is untouched
        src.write_text(self.SRC.replace("g_state = x;", "g_state = x + 1;"),
                       encoding="utf-8")
        records = run_extract(str(tmp_path), cache, ["entry"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["entry"], records, cache, "s1")
        helper = next(r for r in records if r["name"] == "helper")
        assert helper["ai_desc"] == "描述"
        entry = next(r for r in records if r["name"] == "entry")
        assert "ai_desc" not in entry
        # every input description dies with the body, even though the
        # signature is untouched
        assert all("ai_desc" not in i for i in entry["inputs"])

        calls.clear()
        run_enrich(records, fathers, str(tmp_path), cache, "on", "s1")
        assert len(calls) == 3   # entry's summary plus its two inputs
        assert not any("函数名：helper" in p for p in calls)


class TestFreshnessGate:
    """Unchanged code + unchanged entrances ⇒ stages 1-2 hand their caches
    to stage 3 instead of running; a stamp miss re-runs them and the graft
    keeps every paid description of an untouched body."""

    SRC = ("int son(void) { return 1; }\n"
           "int main(void) { return son(); }\n")

    def _project(self, tmp_path, entrances='["main"]', source=None):
        (tmp_path / "main.c").write_text(source or self.SRC,
                                         encoding="utf-8")
        return write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            + modules_toml(entrances))

    def _run(self, cfg):
        archdesign.run(cfg, {})

    def _load(self, cache_dir, kind="functions"):
        with open(_cache_file(cache_dir, kind), encoding="utf-8") as fh:
            return json.load(fh)

    def _canary(self, cache_dir, kind="functions"):
        """Add a record no extract could produce: only an untouched cache
        (a gate hit) can still carry it."""
        data = self._load(cache_dir, kind)
        data[kind].append({"name": "canary", "file": "gone.c",
                           "return_type": "int", "inputs": [],
                           "normalized_body": "", "guards": [],
                           "call_sites": []})
        with open(_cache_file(cache_dir, kind), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    # ── the digest ──────────────────────────────────────────────────

    def test_stamp_is_content_sensitive(self, tmp_path):
        from archdesign.pipeline import code_stamp
        cfg = self._project(tmp_path)  # noqa: creates main.c
        first = code_stamp(str(tmp_path))
        assert code_stamp(str(tmp_path)) == first
        # a touch changes mtime, never the digest
        st = os.stat(str(tmp_path / "main.c"))
        os.utime(str(tmp_path / "main.c"), (st.st_atime, st.st_mtime - 1000))
        assert code_stamp(str(tmp_path)) == first
        # an edit flips it
        (tmp_path / "main.c").write_text(self.SRC + "int x(void) { return 0; }\n",
                                         encoding="utf-8")
        assert code_stamp(str(tmp_path)) != first
        # so does an added file — .h included, extraction reads them
        (tmp_path / "types.h").write_text("typedef int u32;\n",
                                          encoding="utf-8")
        assert code_stamp(str(tmp_path)) != first

    # ── the gate ────────────────────────────────────────────────────

    def test_headers_carry_stamp_and_entrances(self, tmp_path):
        cfg = self._project(tmp_path)
        self._run(cfg)
        from archdesign.pipeline import code_stamp
        stamp = code_stamp(str(tmp_path))
        assert self._load(str(tmp_path / "adcache"))["code_stamp"] == stamp
        fathers = self._load(str(tmp_path / "adcache"), "fathers")
        assert fathers["code_stamp"] == stamp
        assert fathers["entrances"] == ["main"]

    def test_second_run_skips_stages_and_reports(self, tmp_path, caplog):
        cfg = self._project(tmp_path)
        self._run(cfg)
        self._canary(str(tmp_path / "adcache"))
        with caplog.at_level(logging.INFO, logger="archdesign.pipeline"):
            self._run(cfg)
        assert any("stages 1-2 skipped" in r.getMessage()
                   for r in caplog.records)
        # extract never ran: the cache kept its alien record
        assert any(r["name"] == "canary"
                   for r in self._load(str(tmp_path / "adcache"))["functions"])

    def test_code_edit_reruns_but_keeps_descriptions(
            self, tmp_path, monkeypatch):
        from archdesign.enrich import run_enrich
        from archdesign.extract import run_extract
        from archdesign.pipeline import code_stamp
        from archdesign.callsites import run_callsites
        (tmp_path / "main.c").write_text(self.SRC, encoding="utf-8")
        cache = str(tmp_path / "adc")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml",
                              code_stamp(str(tmp_path)))
        fathers = run_callsites(str(tmp_path), ["main"], records, cache,
                                code_stamp(str(tmp_path)))
        monkeypatch.setattr("archdesign.enrich.call_ai_from_config",
                            lambda p: "取常数")
        run_enrich(records, fathers, str(tmp_path), cache, "on",
                   code_stamp(str(tmp_path)))
        # an edit elsewhere: son untouched, main gains a local
        (tmp_path / "main.c").write_text(
            "int son(void) { return 1; }\n"
            "int main(void) { int r = son(); return r + 1; }\n",
            encoding="utf-8")
        stamp2 = code_stamp(str(tmp_path))
        records2 = run_extract(str(tmp_path), cache, ["main"], "cfg.toml",
                               stamp2)
        assert next(r for r in records2
                    if r["name"] == "son")["ai_desc"] == "取常数"
        # the edited body carries no description: absent is the retry queue
        assert "ai_desc" not in next(r for r in records2
                                     if r["name"] == "main")

    def test_entrances_edit_reruns_stages(self, tmp_path):
        cfg = self._project(tmp_path)
        self._run(cfg)
        self._canary(str(tmp_path / "adcache"))
        self._project(tmp_path, entrances='["main", "son"]')
        self._run(cfg)
        # the gate missed (entrances differ) — extract rewrote the cache
        assert not any(r["name"] == "canary"
                       for r in self._load(str(tmp_path / "adcache"))["functions"])

    # ── the skip path is not a bypass ───────────────────────────────

    def test_skip_still_validates_entrances(self, tmp_path, capsys):
        cfg = self._project(tmp_path)
        self._run(cfg)
        # gate-identical headers, but main's record is gone from the cache:
        # a loaded-cache run must still die on an unresolvable entrance
        path = _cache_file(str(tmp_path / "adcache"))
        data = self._load(str(tmp_path / "adcache"))
        data["functions"] = [r for r in data["functions"]
                             if r["name"] != "main"]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        capsys.readouterr()  # drop run 1's output
        with pytest.raises(SystemExit) as exc:
            self._run(cfg)
        assert exc.value.code == 1
        assert 'entrance "main" not found' in capsys.readouterr().err

    def test_corrupt_cache_fails_never_silent_rerun(self, tmp_path, capsys):
        cfg = self._project(tmp_path)
        self._run(cfg)
        with open(_cache_file(str(tmp_path / "adcache")), "w",
                  encoding="utf-8") as fh:
            fh.write("{ broken")
        capsys.readouterr()
        with pytest.raises(SystemExit) as exc:
            self._run(cfg)
        assert exc.value.code == 1
        assert "corrupt archdesign cache" in capsys.readouterr().err


class TestInMemoryHandoff:
    """Data flow rule: the returned list and the written cache are equal, so
    later stages in one run can consume memory and never reload the file."""

    def test_returns_equal_written_caches(self, tmp_path):
        from archdesign.callsites import run_callsites
        from archdesign.extract import run_extract
        (tmp_path / "main.c").write_text(
            "void son(void){}\n"
            "void main(void)\n"
            "{\n"
            "    son();\n"
            "#ifdef X\n"
            "    son();\n"
            "#endif\n"
            "}\n",
            encoding="utf-8")
        cache = str(tmp_path / "adcache")
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml", "s1")
        fathers = run_callsites(str(tmp_path), ["main"], records, cache, "s1")
        with open(_cache_file(cache, "functions"), encoding="utf-8") as f:
            assert json.load(f)["functions"] == records
        with open(_cache_file(cache, "fathers"), encoding="utf-8") as f:
            assert json.load(f)["fathers"] == fathers


class TestDispatchIntegration:
    def test_archdesign_runs_analysis_then_writes_docx(
            self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        write_config(cfg_dir, 'type = "archdesign"\n'
                       f'root_dir = {os.path.relpath(str(proj), str(cfg_dir))!r}\n'
                       'cache_dir = "adcache"\n' + modules_toml('["a"]'))
        dispatch(str(cfg_dir / "swift-doc.toml"))
        # the default format is docx: one module document per module
        document = Document(str(cfg_dir / "out" / "M.docx"))
        assert "a" in [p.text for p in document.paragraphs]
        # both analysis caches ran for real; moduledesign phases untouched
        _cache_file(str(cfg_dir / "adcache"), "functions")
        _cache_file(str(cfg_dir / "adcache"), "fathers")
        assert "extract" not in captured_phases

    def test_unknown_type_lists_both_supported(self, tmp_path, captured_phases, capsys):
        cfg = write_config(tmp_path, 'type = "apidoc"\nroot_dir = "."\n')
        with pytest.raises(SystemExit):
            dispatch(cfg)
        captured = capsys.readouterr().err
        assert "moduledesign" in captured
        assert "archdesign" in captured

    def test_folder_routing_reads_type_before_any_doctype_assumption(
            self, tmp_path, monkeypatch, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        write_config(cfg_dir, MINIMAL.replace('root_dir = "."',
                       f'root_dir = {os.path.relpath(str(proj), str(cfg_dir))!r}'))
        seen = []
        monkeypatch.setattr(archdesign, "run", lambda p, raw: seen.append(p))
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        main()
        assert len(seen) == 1
        assert seen[0].endswith("swift-doc.toml")


# ── stage 4 docgen ───────────────────────────────────────────────────

_UNSET = object()


def _record(name, file="f.c", *, guards=None, declaration=_UNSET,
            return_type="void", inputs=None, ai_desc=None):
    record = {
        "name": name,
        "file": file,
        "return_type": return_type,
        "inputs": list(inputs or []),
        "normalized_body": name,
        "guards": list(guards or []),
        "declaration": (f"void {name}(void)" if declaration is _UNSET
                        else declaration),
    }
    if ai_desc is not None:
        record["ai_desc"] = ai_desc
    return record


def _input(name, direction="in", kind="parameter", ai_desc=None):
    inp = {"name": name, "type": "int", "kind": kind,
           "direction": direction}
    if ai_desc is not None:
        inp["ai_desc"] = ai_desc
    return inp


def _site(son, file="f.c", guards=None, arms=None):
    return {"son": son, "file": file,
            "condition": {"guards": list(guards or []),
                          "arms": list(arms or [])}}


def _father(name, file="f.c", sites=(), callers=()):
    return {"name": name, "file": file,
            "call_sites": list(sites), "callers": list(callers)}


class TestConditionText:
    """The 有效等价类/无效等价类 seam: one bullet per condition piece."""

    def test_ungated_condition_is_always_valid(self):
        condition = {"guards": [], "arms": []}
        assert valid_items(condition) == ["任何条件均成立"]
        assert invalid_items(condition) == ["无"]

    def test_single_guard_defines_the_flag(self):
        condition = {"guards": ["PLATFORM_EVC"], "arms": []}
        assert valid_items(condition) == ["定义了PLATFORM_EVC"]
        assert invalid_items(condition) == ["未定义PLATFORM_EVC"]

    def test_negated_guard_flips_the_phrases(self):
        condition = {"guards": ["!WIN32"], "arms": []}
        assert valid_items(condition) == ["未定义WIN32"]
        assert invalid_items(condition) == ["定义了WIN32"]

    def test_each_guard_is_its_own_bullet(self):
        condition = {"guards": ["PLATFORM_CVC_300C", "!WIN32"], "arms": []}
        assert valid_items(condition) == [
            "定义了PLATFORM_CVC_300C", "未定义WIN32"]
        assert invalid_items(condition) == [
            "未定义PLATFORM_CVC_300C", "定义了WIN32"]

    def test_complex_guard_is_copied_verbatim(self):
        condition = {"guards": ["(1U == LRBG_POSITION_PRINT_ENABLE)"],
                     "arms": []}
        assert valid_items(condition) == [
            "(1U == LRBG_POSITION_PRINT_ENABLE)"]
        assert invalid_items(condition) == [
            "!((1U == LRBG_POSITION_PRINT_ENABLE))"]

    def test_complex_guard_composes_with_translated_arms(self):
        condition = {"guards": ["defined(A) && !defined(B)"],
                     "arms": [{"kind": "if", "text": "ready()"}]}
        assert valid_items(condition) == [
            "defined(A) && !defined(B)", "ready()"]
        assert invalid_items(condition) == [
            "!(defined(A) && !defined(B))", "非(ready())"]

    def test_comparison_operator_words(self):
        cases = {
            "A == B": ("A 等于 B", "A 不等于 B"),
            "A != B": ("A 不等于 B", "A 等于 B"),
            "A > B": ("A 大于 B", "A 小于等于 B"),
            "A >= B": ("A 大于等于 B", "A 小于 B"),
            "A < B": ("A 小于 B", "A 大于等于 B"),
            "A <= B": ("A 小于等于 B", "A 大于 B"),
        }
        for text, (valid, invalid) in cases.items():
            condition = {"guards": [],
                         "arms": [{"kind": "if", "text": text}]}
            assert valid_items(condition) == [valid]
            assert invalid_items(condition) == [invalid]

    def test_logical_arm_conjoins_and_negates_by_de_morgan(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if", "text": "A == 1 && B > 2"}]}
        assert valid_items(condition) == ["A 等于 1 且 B 大于 2"]
        assert invalid_items(condition) == ["A 不等于 1 或 B 小于等于 2"]

    def test_nested_arms_are_separate_bullets(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if", "text": "A == 1"},
                              {"kind": "if", "text": "B > C"}]}
        assert valid_items(condition) == ["A 等于 1", "B 大于 C"]
        assert invalid_items(condition) == ["A 不等于 1", "B 小于等于 C"]

    def test_guards_and_arms_are_separate_bullets(self):
        condition = {"guards": ["PLATFORM_CVC_300C"],
                     "arms": [{"kind": "if", "text": "ready()"}]}
        assert valid_items(condition) == [
            "定义了PLATFORM_CVC_300C", "ready()"]
        assert invalid_items(condition) == [
            "未定义PLATFORM_CVC_300C", "非(ready())"]

    def test_else_arm_negation_flips_back(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if",
                               "text": "!(OBS_TRUE == flag)"}]}
        assert valid_items(condition) == ["OBS_TRUE 不等于 flag"]
        assert invalid_items(condition) == ["OBS_TRUE 等于 flag"]

    def test_precedence_is_kept_with_parentheses(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if", "text": "A && (B || C)"}]}
        assert valid_items(condition) == ["A 且 (B 或 C)"]
        assert invalid_items(condition) == ["非(A) 或 (非(B) 且 非(C))"]

    def test_cast_operands_stay_verbatim(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if",
                               "text": "(UINT_32)g_cycle <= 1"}]}
        assert valid_items(condition) == ["(UINT_32)g_cycle 小于等于 1"]
        assert invalid_items(condition) == ["(UINT_32)g_cycle 大于 1"]

    def test_case_arm_is_an_equality(self):
        condition = {"guards": [],
                     "arms": [{"kind": "case", "switch": "msg_type",
                               "arm": ["MSG_ACK"]}]}
        assert valid_items(condition) == ["msg_type 等于 MSG_ACK"]
        assert invalid_items(condition) == ["msg_type 不等于 MSG_ACK"]

    def test_stacked_case_labels_are_alternatives(self):
        condition = {"guards": [],
                     "arms": [{"kind": "case", "switch": "msg_type",
                               "arm": ["MSG_NACK", "MSG_ERR"]}]}
        assert valid_items(condition) == [
            "msg_type 等于 MSG_NACK 或 msg_type 等于 MSG_ERR"]
        assert invalid_items(condition) == [
            "msg_type 不等于 MSG_NACK 且 msg_type 不等于 MSG_ERR"]

    def test_default_avoids_every_label(self):
        condition = {"guards": [],
                     "arms": [{"kind": "default", "switch": "msg_type",
                               "arm": ["MSG_ACK", "MSG_NACK"]}]}
        assert valid_items(condition) == [
            "msg_type 不等于 MSG_ACK 且 msg_type 不等于 MSG_NACK"]
        assert invalid_items(condition) == [
            "msg_type 等于 MSG_ACK 或 msg_type 等于 MSG_NACK"]

    def test_default_without_labels_contributes_nothing(self):
        condition = {"guards": [],
                     "arms": [{"kind": "default", "switch": "x", "arm": []}]}
        assert valid_items(condition) == ["任何条件均成立"]
        assert invalid_items(condition) == ["无"]

    def test_switch_arm_composes_with_other_pieces(self):
        condition = {
            "guards": ["PLATFORM_CVC_300C"],
            "arms": [
                {"kind": "case", "switch": "state", "arm": ["NORMAL"]},
                {"kind": "if", "text": "ready()"},
            ],
        }
        assert valid_items(condition) == [
            "定义了PLATFORM_CVC_300C", "state 等于 NORMAL", "ready()"]
        assert invalid_items(condition) == [
            "未定义PLATFORM_CVC_300C", "state 不等于 NORMAL", "非(ready())"]

    def test_range_label_falls_back(self):
        condition = {"guards": [],
                     "arms": [{"kind": "case", "switch": "x",
                               "arm": ["1 ... 5"]}]}
        assert valid_items(condition) == [
            json.dumps(condition, ensure_ascii=False)]
        assert invalid_items(condition) == []

    def test_while_condition_is_translated(self):
        condition = {"guards": [],
                     "arms": [{"kind": "loop", "text": "while (i < 100)"}]}
        assert valid_items(condition) == ["i 小于 100"]
        assert invalid_items(condition) == ["i 大于等于 100"]

    def test_for_translates_only_the_condition(self):
        condition = {"guards": [],
                     "arms": [{"kind": "loop",
                               "text": "for (int i = 0; i < 100; i++)"}]}
        assert valid_items(condition) == ["i 小于 100"]
        assert invalid_items(condition) == ["i 大于等于 100"]

    def test_do_while_header_reads_like_a_while(self):
        # Stage 2 stores a do's trailing header as "while (cond)".
        condition = {"guards": [],
                     "arms": [{"kind": "loop", "text": "while (again())"}]}
        assert valid_items(condition) == ["again()"]
        assert invalid_items(condition) == ["非(again())"]

    def test_empty_or_true_loop_condition_contributes_nothing(self):
        for text in ("for (;;)", "for (i = 0; ; i++)", "while (1)"):
            condition = {"guards": [],
                         "arms": [{"kind": "loop", "text": text}]}
            assert valid_items(condition) == ["任何条件均成立"]
            assert invalid_items(condition) == ["无"]

    def test_loops_are_separate_bullets(self):
        condition = {"guards": [],
                     "arms": [{"kind": "loop", "text": "while (i < 3)"},
                              {"kind": "loop", "text": "while (j < 4)"}]}
        assert valid_items(condition) == ["i 小于 3", "j 小于 4"]
        assert invalid_items(condition) == ["i 大于等于 3", "j 大于等于 4"]

    def test_unparseable_loop_header_falls_back(self):
        condition = {"guards": [],
                     "arms": [{"kind": "loop", "text": "while ("}]}
        assert valid_items(condition) == [
            json.dumps(condition, ensure_ascii=False)]
        assert invalid_items(condition) == []

    def test_unparseable_arm_falls_back(self):
        condition = {"guards": [],
                     "arms": [{"kind": "if", "text": "A =="}]}
        assert valid_items(condition) == [
            json.dumps(condition, ensure_ascii=False)]
        assert invalid_items(condition) == []


class TestDocgenMarkdown:
    """Stage 4 on synthetic cache data: section clauses, joins, placeholders,
    and the two-class sons table."""

    def _run(self, tmp_path, records, fathers, modules=None, fmt="markdown"):
        out = tmp_path / "docs"
        paths = run_docgen(
            records, fathers,
            modules or [{"name": "M", "entrances": ["entry"]}],
            str(tmp_path), str(out), fmt)
        return out, paths

    def _text(self, out, name="M.md"):
        return (out / name).read_text(encoding="utf-8")

    def test_section_layout_and_raw_condition(self, tmp_path):
        records = [
            _record("entry",
                    inputs=[_input("flag", "in out", "Global variable"),
                            _input("x", "in", ai_desc="输入量")],
                    ai_desc="入口处理"),
            _record("son", return_type="int", ai_desc="子功能"),
        ]
        fathers = [_father("entry", sites=[_site("son")],
                           callers=["caller_a", "caller_b"])]
        out, paths = self._run(tmp_path, records, fathers)
        assert paths == [str(out / "M.md")]
        text = self._text(out)
        assert text.startswith("# M\n\n## entry\n\n")
        assert ("入口处理。函数：void entry(void)"
                "该函数由 caller_a、caller_b 调用，无返回值。") in text
        assert ("输入参数\n- flag（in out）：no description\n"
                "- x（in）：输入量") in text
        assert "| 函数名称 | 描述 | 有效等价类 | 无效等价类 |" in text
        assert "| son | 子功能 | • 任何条件均成立 | • 无 |" in text
        assert "###" not in text

    def test_if_arm_renders_translated_classes(self, tmp_path):
        records = [_record("entry"), _record("son")]
        fathers = [_father("entry", sites=[
            _site("son", arms=[{"kind": "if", "text": "A == B"}])])]
        out, _paths = self._run(tmp_path, records, fathers)
        assert ("| son | no description | • A 等于 B | • A 不等于 B |"
                in self._text(out))

    def test_header_folds_a_multiline_declaration(self, tmp_path):
        records = [_record(
            "entry", declaration="static unsigned long\nentry(void)")]
        fathers = [_father("entry")]
        out, _paths = self._run(tmp_path, records, fathers)
        assert ("no description。函数：static unsigned long entry(void)"
                "该函数无工程内调用者，无返回值。无输入。") in self._text(out)

    def test_placeholders_and_return_type(self, tmp_path):
        records = [_record("entry", declaration=None, return_type="int")]
        fathers = [_father("entry", sites=[_site("outside", file=None)])]
        out, _paths = self._run(tmp_path, records, fathers)
        text = self._text(out)
        assert ("no description。函数：（声明不可用）"
                "该函数无工程内调用者，返回 int。无输入。") in text
        assert "| outside | no description |" in text

    def test_duplicate_rows_collapse(self, tmp_path):
        records = [_record("entry"), _record("son")]
        fathers = [_father("entry", sites=[_site("son"), _site("son")])]
        out, _paths = self._run(tmp_path, records, fathers)
        assert self._text(out).count("| son | no description |") == 1

    def test_same_file_variants_keep_each_description(self, tmp_path):
        records = [
            _record("entry"),
            _record("son", guards=["PLATFORM_EVC"], ai_desc="EVC方向"),
            _record("son", guards=["PLATFORM_CVC_300C"], ai_desc="300C方向"),
        ]
        fathers = [_father("entry", sites=[_site("son")])]
        out, _paths = self._run(tmp_path, records, fathers)
        assert ("| son | PLATFORM_EVC：EVC方向；"
                "PLATFORM_CVC_300C：300C方向 |") in self._text(out)

    def test_multi_tu_sons_get_a_file_suffix(self, tmp_path):
        records = [
            _record("entry"),
            _record("son", file="a/one.c", ai_desc="甲"),
            _record("son", file="b/two.c", ai_desc="乙"),
        ]
        fathers = [_father("entry", sites=[
            _site("son", "a/one.c"), _site("son", "b/two.c")])]
        out, _paths = self._run(tmp_path, records, fathers)
        text = self._text(out)
        assert "| son（one.c） | 甲 |" in text
        assert "| son（two.c） | 乙 |" in text

    def test_shared_basename_uses_relative_path(self, tmp_path):
        one = str(tmp_path / "a" / "one.c")
        two = str(tmp_path / "b" / "one.c")
        records = [
            _record("entry"),
            _record("son", file=one),
            _record("son", file=two),
        ]
        fathers = [_father("entry", sites=[
            _site("son", one), _site("son", two)])]
        out, _paths = self._run(tmp_path, records, fathers)
        text = self._text(out)
        assert "| son（a/one.c） |" in text
        assert "| son（b/one.c） |" in text

    def test_multi_variant_father_renders_one_block_per_variant(self,
                                                               tmp_path):
        records = [
            _record("entry", guards=["PLATFORM_EVC"], ai_desc="EVC入口"),
            _record("entry", guards=["PLATFORM_CVC_300C"],
                    ai_desc="300C入口"),
            _record("son"),
        ]
        fathers = [_father("entry", sites=[_site("son")])]
        out, _paths = self._run(tmp_path, records, fathers)
        text = self._text(out)
        assert "### PLATFORM_EVC" in text
        assert "EVC入口。函数：" in text
        assert "### PLATFORM_CVC_300C" in text
        assert "300C入口。函数：" in text
        assert text.count("| 函数名称 |") == 1

    def test_condition_pipes_are_escaped(self, tmp_path):
        records = [_record("entry"), _record("son")]
        fathers = [_father("entry", sites=[
            _site("son", guards=["A || B"])])]
        out, _paths = self._run(tmp_path, records, fathers)
        assert (r"| son | no description | • A \|\| B | • !(A \|\| B) |"
                in self._text(out))

    def test_module_filename_is_sanitized(self, tmp_path):
        records = [_record("entry")]
        fathers = [_father("entry")]
        out, paths = self._run(
            tmp_path, records, fathers,
            modules=[{"name": "A/B C:D", "entrances": ["entry"]}])
        assert paths == [str(out / "A_B_C_D.md")]
        assert (out / "A_B_C_D.md").is_file()

    def test_sanitized_filename_collision_fails_before_writing(self, tmp_path):
        records = [_record("e1"), _record("e2")]
        fathers = [_father("e1"), _father("e2")]
        modules = [{"name": "A/B", "entrances": ["e1"]},
                   {"name": "A:B", "entrances": ["e2"]}]
        out = tmp_path / "docs"
        with pytest.raises(SystemExit) as exc:
            run_docgen(records, fathers, modules, str(tmp_path), str(out),
                       "markdown")
        assert exc.value.code == 1
        assert not out.exists()

    def test_missing_father_record_fails(self, tmp_path, capsys):
        with pytest.raises(SystemExit):
            run_docgen([], [_father("ghost")],
                       [{"name": "M", "entrances": ["ghost"]}],
                       str(tmp_path), str(tmp_path / "docs"), "markdown")
        assert ("no function record for entrance"
                in capsys.readouterr().err)

    def test_unknown_format_is_not_implemented(self, tmp_path):
        with pytest.raises(NotImplementedError, match="pdf"):
            run_docgen([], [], [{"name": "M", "entrances": []}],
                       str(tmp_path), str(tmp_path / "docs"), "pdf")
        assert not (tmp_path / "docs").exists()


class TestDocgenDocx:
    """Stage 4 docx: the markdown model in Word — same headings and clauses,
    a real bulleted list in each class cell."""

    def _run(self, tmp_path, records, fathers, modules=None):
        out = tmp_path / "docs"
        paths = run_docgen(
            records, fathers,
            modules or [{"name": "M", "entrances": ["entry"]}],
            str(tmp_path), str(out), "docx")
        return out, paths

    @staticmethod
    def _document(out, name="M.docx"):
        return Document(str(out / name))

    @staticmethod
    def _rows(document):
        return [[cell.text for cell in row.cells]
                for row in document.tables[0].rows]

    def test_section_layout_and_sons_table(self, tmp_path):
        records = [
            _record("entry",
                    inputs=[_input("flag", "in out", "Global variable"),
                            _input("x", "in", ai_desc="输入量")],
                    ai_desc="入口处理"),
            _record("son", ai_desc="子功能"),
        ]
        fathers = [_father("entry", sites=[_site("son")],
                           callers=["caller_a", "caller_b"])]
        out, paths = self._run(tmp_path, records, fathers)
        assert paths == [str(out / "M.docx")]
        document = self._document(out)
        paragraphs = [p.text for p in document.paragraphs]
        assert paragraphs.index("M") < paragraphs.index("entry")
        assert ("入口处理。函数：void entry(void)"
                "该函数由 caller_a、caller_b 调用，无返回值。") in paragraphs
        assert "输入参数" in paragraphs
        assert "x（in）：输入量" in paragraphs
        assert self._rows(document) == [
            ["函数名称", "描述", "有效等价类", "无效等价类"],
            ["son", "子功能", "• 任何条件均成立", "• 无"],
        ]

    def test_multi_variant_father_uses_heading_3(self, tmp_path):
        records = [
            _record("entry", guards=["PLATFORM_EVC"], ai_desc="EVC入口"),
            _record("entry", guards=["PLATFORM_CVC_300C"],
                    ai_desc="300C入口"),
        ]
        fathers = [_father("entry")]
        out, _paths = self._run(tmp_path, records, fathers)
        paragraphs = [p.text for p in self._document(out).paragraphs]
        assert paragraphs.index("entry") < paragraphs.index("PLATFORM_EVC")
        assert "PLATFORM_CVC_300C" in paragraphs
        assert any(p.startswith("EVC入口。函数：") for p in paragraphs)
        assert any(p.startswith("300C入口。函数：") for p in paragraphs)

    def test_module_filename_is_sanitized(self, tmp_path):
        records = [_record("entry")]
        fathers = [_father("entry")]
        out, paths = self._run(
            tmp_path, records, fathers,
            modules=[{"name": "A/B C:D", "entrances": ["entry"]}])
        assert paths == [str(out / "A_B_C_D.docx")]
        assert (out / "A_B_C_D.docx").is_file()


class TestDocgenPipeline:
    """Stage 4 through the real pipeline: markdown and docx both write."""

    def test_markdown_run_writes_one_file_per_module(self, tmp_path):
        (tmp_path / "main.c").write_text(
            "int son(void) { return 1; }\n"
            "void main(void) { (void)son(); }\n",
            encoding="utf-8")
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            'format = "markdown"\noutput_folder = "docs"\n'
            + modules_toml('["main"]', name="Core"))
        archdesign.run(cfg, {})
        text = (tmp_path / "docs" / "Core.md").read_text(encoding="utf-8")
        assert text.startswith("# Core\n\n## main\n")
        assert ("no description。函数：void main(void)"
                "该函数无工程内调用者，无返回值。无输入。") in text
        assert "| son | no description |" in text

    def test_docx_run_writes_one_file_per_module(self, tmp_path):
        (tmp_path / "main.c").write_text(
            "int son(void) { return 1; }\n"
            "void main(void) { (void)son(); }\n",
            encoding="utf-8")
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            + ONE_MODULE)
        archdesign.run(cfg, {})
        document = Document(str(tmp_path / "out" / "M.docx"))
        paragraphs = [p.text for p in document.paragraphs]
        assert "M" in paragraphs and "main" in paragraphs
        assert any("void main(void)" in p for p in paragraphs)
        rows = [[cell.text for cell in row.cells]
                for row in document.tables[0].rows]
        assert rows[1][0] == "son"
