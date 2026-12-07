"""archdesign: v2 config schema, stage-1 extraction, entrance validation."""

import json
import logging
import os

import pytest

import archdesign
from archdesign.config import ARCHDESIGN_CONFIG_TEMPLATE, load_toml
from archdesign.entrances import validate_entrances
from cli import dispatch, main
from tests.helpers import make_project, write_config

MINIMAL = 'type = "archdesign"\nroot_dir = "."\nentrances = ["main"]\n'
BASE = 'type = "archdesign"\nroot_dir = "."\n'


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
        assert config["entrances"] == ["main"]
        assert config["output_folder"] == "out"
        assert config["verbose"] is False
        assert config["format"] == "docx"
        assert config["ai"] == "off"
        assert config["cache_dir"] == ""

    def test_root_dir_required(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\nentrances = ["main"]\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err

    def test_entrances_required(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "."\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "entrances must be a non-empty list" in capsys.readouterr().err

    def test_entrances_empty_list_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + "entrances = []\n")
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "entrances must be a non-empty list" in capsys.readouterr().err

    def test_entrances_non_string_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + "entrances = [42]\n")
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "entrances[0] must be a non-empty string" in capsys.readouterr().err

    def test_duplicate_entrances_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, BASE + 'entrances = ["main", "main"]\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "duplicate entrance name(s) main" in capsys.readouterr().err

    def test_entrances_are_stripped(self, tmp_path):
        cfg = write_config(tmp_path, BASE + 'entrances = [" main ", "proc"]\n')
        assert load_toml(cfg)["entrances"] == ["main", "proc"]

    def test_invalid_format_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, MINIMAL + 'format = "pdf"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "invalid format" in capsys.readouterr().err

    def test_invalid_ai_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, MINIMAL + 'ai = "yes"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "invalid ai" in capsys.readouterr().err

    def test_unknown_top_level_key_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, MINIMAL + 'group_by = "file"\n')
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
        assert config["entrances"] == ["main"]
        assert config["format"] == "docx"
        assert config["ai"] == "off"


class TestStage1Extract:
    """End-to-end stage 1 through the runner: cache written, then the
    honest stages-2-4 stop."""

    def _run_stage1(self, tmp_path, c_source, entrances='["main"]'):
        (tmp_path / "main.c").write_text(c_source, encoding="utf-8")
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            f"entrances = {entrances}\n")
        with pytest.raises(NotImplementedError, match="stages 3-4"):
            archdesign.run(cfg, {})
        with open(_cache_file(str(tmp_path / "adcache")), encoding="utf-8") as f:
            return json.load(f)

    def test_writes_pruned_functions_cache(self, tmp_path):
        data = self._run_stage1(
            tmp_path,
            "void helper(int *out) { (void)out; }\n"
            "int main(void) { helper(0); return 0; }\n")
        assert set(data) == {"version", "functions"}
        assert data["version"]
        by_name = {r["name"]: r for r in data["functions"]}
        assert set(by_name) == {"helper", "main"}
        record = by_name["main"]
        assert set(record) == {"name", "file", "return_type", "inputs",
                               "normalized_body"}
        assert record["file"].endswith("main.c")
        assert "helper" in record["normalized_body"]
        # no line numbers, no hashes, no calls, no called_by,
        # no conditional_macros
        for rec in data["functions"]:
            for inp in rec["inputs"]:
                assert set(inp) <= {"name", "type", "kind", "direction", "type_ref"}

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

    def test_variant_duplicates_deduped_with_warning(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING):
            data = self._run_stage1(tmp_path, """
#ifdef PLATFORM_A
void boot(void) { a_call(); }
#endif
#ifdef PLATFORM_B
void boot(void) { b_call(); }
#endif
""", entrances='["boot"]')
        boots = [r for r in data["functions"] if r["name"] == "boot"]
        # one (name, file) record survives, deterministically (scan order);
        # which variant wins is not part of the contract
        assert len(boots) == 1
        assert "a_call" in boots[0]["normalized_body"] or \
            "b_call" in boots[0]["normalized_body"]
        assert "duplicate definition of boot" in caplog.text

    def test_missing_root_dir_fails(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "nope"\n'
                           'entrances = ["main"]\n')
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
        with pytest.raises(NotImplementedError):
            archdesign.run(cfg, {})
        assert _cache_file(str(default))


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
                           'cache_dir = "adcache"\nentrances = ["ghost"]\n')
        with pytest.raises(SystemExit) as exc:
            archdesign.run(cfg, {})
        assert exc.value.code == 1
        assert 'entrance "ghost" not found in the tree' in capsys.readouterr().err
        # strict UX: stage 1 finished, stage 2 never started — no partial cache
        names = [e.name for e in os.scandir(str(tmp_path / "adcache"))]
        assert any("_functions.json" in n for n in names)
        assert not any("_fathers.json" in n for n in names)


class TestStage2Callsites:
    """Guard analysis end to end through the runner: fathers.json rows."""

    def _stage2(self, tmp_path, files: dict[str, str],
                entrances: str = '["main"]') -> dict:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\ncache_dir = "adcache"\n'
            f"entrances = {entrances}\n")
        with pytest.raises(NotImplementedError, match="stages 3-4"):
            archdesign.run(cfg, {})
        with open(_cache_file(str(tmp_path / "adcache"), "fathers"),
                  encoding="utf-8") as f:
            return json.load(f)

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
        assert rows[0]["condition"] == {"always": True}
        assert rows[1]["condition"] == {"guards": ["PLATFORM_EVC"]}
        assert rows[2]["condition"] == {"guards": ["!NO_LOG"]}
        assert rows[3]["condition"] == {"guards": ["NO_LOG"]}  # ifndef #else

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
        assert rows[0]["condition"] == {"guards": ["PLAT_A"]}
        assert rows[1]["condition"] == {"guards": ["PLAT_B"]}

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

    def test_fathers_shape_and_order(self, tmp_path):
        (tmp_path / "second.c").write_text("int run(void){ return 0; }\n",
                                           encoding="utf-8")
        data = self._stage2(tmp_path, {
            "main.c": "void main(void){ }\n",
        }, entrances='["run", "main"]')
        assert set(data) == {"version", "fathers"}
        assert [f["name"] for f in data["fathers"]] == ["run", "main"]
        for father in data["fathers"]:
            assert set(father) == {"name", "file", "call_sites"}
            assert os.path.isabs(father["file"])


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
        records = run_extract(str(tmp_path), cache, ["main"], "cfg.toml")
        fathers = run_callsites(str(tmp_path), ["main"], records, cache)
        with open(_cache_file(cache, "functions"), encoding="utf-8") as f:
            assert json.load(f)["functions"] == records
        with open(_cache_file(cache, "fathers"), encoding="utf-8") as f:
            assert json.load(f)["fathers"] == fathers


class TestDispatchIntegration:
    def test_archdesign_runs_analysis_then_fails_friendly(self, tmp_path,
                                                          captured_phases, capsys):
        proj, cfg_dir = make_project(tmp_path)
        write_config(cfg_dir, 'type = "archdesign"\n'
                       f'root_dir = {os.path.relpath(str(proj), str(cfg_dir))!r}\n'
                       'cache_dir = "adcache"\nentrances = ["a"]\n')
        with pytest.raises(SystemExit) as exc:
            dispatch(str(cfg_dir / "swift-doc.toml"))
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "archdesign" in captured
        assert "not implemented" in captured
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
