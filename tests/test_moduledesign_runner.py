import json
import os
import pytest

from moduledesign.runner import run, validate_paths
from tests.helpers import make_project, write_config


class TestValidatePaths:
    def test_analyse_dir_inside_root_dir_passes(self, tmp_dir):
        sub = os.path.join(tmp_dir, "sub")
        os.makedirs(sub)
        validate_paths(tmp_dir, [sub])

    def test_multiple_analyse_dirs_pass(self, tmp_dir):
        sub1 = os.path.join(tmp_dir, "sub1")
        sub2 = os.path.join(tmp_dir, "sub2")
        os.makedirs(sub1)
        os.makedirs(sub2)
        validate_paths(tmp_dir, [sub1, sub2])

    def test_analyse_dir_same_as_root_dir_passes(self, tmp_dir):
        validate_paths(tmp_dir, [tmp_dir])

    def test_analyse_dir_outside_root_dir_raises(self, tmp_dir):
        outside = os.path.join(os.path.dirname(tmp_dir), "other")
        os.makedirs(outside, exist_ok=True)
        with pytest.raises(ValueError, match="inside root_dir"):
            validate_paths(tmp_dir, [outside])

    def test_one_bad_dir_in_list_raises(self, tmp_dir):
        sub = os.path.join(tmp_dir, "sub")
        os.makedirs(sub)
        outside = os.path.join(os.path.dirname(tmp_dir), "other")
        os.makedirs(outside, exist_ok=True)
        with pytest.raises(ValueError, match="inside root_dir"):
            validate_paths(tmp_dir, [sub, outside])

    def test_analyse_dir_on_different_drive_raises(self, tmp_dir):
        with pytest.raises(ValueError):
            validate_paths(tmp_dir, ["Z:\\nonexistent"])


class TestRun:
    """moduledesign.run(): option resolution, validation, and phase wiring."""

    def test_relative_paths_resolve_against_config_dir(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(
            cfg_dir,
            'root_dir = "../proj"\noutput_folder = "docs"\ncache_dir = "cache"\n',
        )
        run(cfg, {})
        expected_root = os.path.normpath(os.path.join(str(cfg_dir), "..", "proj"))
        extract = captured_phases["extract"]
        docgen = captured_phases["docgen"]
        assert extract.root_dir == expected_root
        assert docgen.output_folder == os.path.normpath(os.path.join(str(cfg_dir), "docs"))
        assert docgen.cache_dir == os.path.normpath(os.path.join(str(cfg_dir), "cache"))

    def test_absolute_paths_pass_through(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(
            cfg_dir,
            f'root_dir = {json.dumps(str(proj))}\noutput_folder = {str(tmp_path / "out")!r}\n',
        )
        run(cfg, {})
        assert captured_phases["extract"].root_dir == str(proj)
        assert captured_phases["docgen"].output_folder == str(tmp_path / "out")

    def test_root_dir_required(self, tmp_path, captured_phases, capsys):
        _, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, 'format = "docx"\n')
        with pytest.raises(SystemExit) as exc:
            run(cfg, {})
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err

    def test_builtin_defaults_applied(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\n')
        run(cfg, {})
        extract = captured_phases["extract"]
        docgen = captured_phases["docgen"]
        assert docgen.format == "docx"
        assert docgen.group_by == "file"
        assert docgen.style == "plain"
        assert extract.ai == "off"
        assert extract.ai_workers == 6
        assert docgen.out_param_location == "inputs"
        assert docgen.embedded_global_reference == "no"
        # output_folder default resolves next to the config file
        assert docgen.output_folder == os.path.normpath(os.path.join(str(cfg_dir), "out"))
        # analyse_dirs falls back to root_dir
        assert docgen.analyse_dirs == [str(proj)]

    def test_toml_options_passed_through(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(
            cfg_dir,
            "\n".join([
                f'root_dir = {json.dumps(str(proj))}',
                'format = "markdown"',
                'group_by = "function"',
                'style = "table"',
                'ai = "off"',
                "ai_workers = 3",
                'embedded_global_reference = "yes"',
                'out_param_location = "outputs"',
                "[ignore]",
                'calls = ["free", "malloc"]',
                'types = ["WORD"]',
                'kinds = ["typedef"]',
                "[define]",
                'macros = ["DEBUG"]',
                "[sections]",
                "algorithm = false",
            ]) + "\n",
        )
        run(cfg, {})
        extract = captured_phases["extract"]
        docgen = captured_phases["docgen"]
        assert extract.ai_workers == 3
        assert extract.defines == {"DEBUG"}
        assert docgen.format == "markdown"
        assert docgen.group_by == "function"
        assert docgen.style == "table"
        assert docgen.ignore_calls == {"free", "malloc"}
        assert docgen.ignore_types == {"WORD"}
        assert docgen.ignore_kinds == ["typedef"]
        assert docgen.embedded_global_reference == "yes"
        assert docgen.out_param_location == "outputs"
        assert docgen.sections["algorithm"] is False
        assert docgen.sections["interface"] is True

    def test_analyse_dirs_resolved_against_root_dir(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        (proj / "bsw").mkdir()
        cfg = write_config(
            cfg_dir,
            f'root_dir = {json.dumps(str(proj))}\nanalyse_dirs = ["bsw"]\n',
        )
        run(cfg, {})
        assert captured_phases["docgen"].analyse_dirs == [
            os.path.normpath(os.path.join(str(proj), "bsw"))]

    def test_analyse_dir_outside_root_dir_fails(self, tmp_path, captured_phases, capsys):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(
            cfg_dir,
            f'root_dir = {json.dumps(str(proj))}\nanalyse_dirs = ["../cfg"]\n',
        )
        with pytest.raises(SystemExit) as exc:
            run(cfg, {})
        assert exc.value.code == 1
        assert "must be inside root_dir" in capsys.readouterr().err

    @pytest.mark.parametrize("key,value", [
        ("format", '"pdf"'),
        ("style", '"neon"'),
        ("group_by", '"folder"'),
        ("ai", '"maybe"'),
        ("out_param_location", '"both"'),
        ("embedded_global_reference", '"maybe"'),
    ])
    def test_invalid_choice_errors(self, tmp_path, captured_phases, capsys, key, value):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\n{key} = {value}\n')
        with pytest.raises(SystemExit) as exc:
            run(cfg, {})
        assert exc.value.code == 1
        assert f"invalid {key}" in capsys.readouterr().err

    def test_invalid_ai_workers_errors(self, tmp_path, captured_phases, capsys):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\nai_workers = "many"\n')
        with pytest.raises(SystemExit) as exc:
            run(cfg, {})
        assert exc.value.code == 1
        assert "ai_workers must be an integer" in capsys.readouterr().err

    def test_ai_on_triggers_onboarding(self, tmp_path, monkeypatch, captured_phases):
        import moduledesign.runner as runner
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\nai = "on"\n')
        called = []
        monkeypatch.setattr(runner, "ensure_ai_config_interactive", lambda: called.append(True))
        run(cfg, {})
        assert called == [True]
