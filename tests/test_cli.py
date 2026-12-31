import glob
import json
import logging
import os
import pytest

from cli import configure_logging, dispatch, main
from tests.helpers import make_project, write_config


class TestConfigureLogging:
    def test_default_log_level_is_info(self):
        configure_logging(verbose=False)
        root = logging.getLogger()
        assert root.level == logging.INFO

    def test_verbose_sets_debug_level(self):
        configure_logging(verbose=True)
        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_third_party_loggers_are_suppressed(self):
        configure_logging(verbose=True)
        assert logging.getLogger("PIL").level == logging.INFO
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING


class TestDispatch:
    """The type-key routing seam between cli and doctype packages."""

    def test_dispatch_routes_to_moduledesign(self, tmp_path, monkeypatch):
        import moduledesign
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\n')
        seen = []
        monkeypatch.setattr(moduledesign, "run", lambda p, raw: seen.append((p, raw.get("type"))))
        dispatch(cfg)
        assert seen == [(cfg, "moduledesign")]

    def test_missing_type_key_fails(self, tmp_path, captured_phases, capsys):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\n')
        with pytest.raises(SystemExit) as exc:
            dispatch(cfg)
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "type is required" in captured
        assert "moduledesign" in captured and "archdesign" in captured

    def test_unknown_document_type_errors(self, tmp_path, captured_phases, capsys):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'type = "apidoc"\nroot_dir = {json.dumps(str(proj))}\n')
        with pytest.raises(SystemExit) as exc:
            dispatch(cfg)
        assert exc.value.code == 1
        assert "unknown document type 'apidoc'" in capsys.readouterr().err

    def test_invalid_toml_fails_friendly(self, tmp_path, captured_phases, capsys):
        cfg = write_config(tmp_path, "[broken\n")
        with pytest.raises(SystemExit) as exc:
            dispatch(cfg)
        assert exc.value.code == 1
        assert "invalid TOML" in capsys.readouterr().err

    def test_verbose_toml_key_drives_logging(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\nverbose = true\n')
        dispatch(cfg)
        assert captured_phases["verbose"] is True

    def test_verbose_defaults_to_false(self, tmp_path, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = write_config(cfg_dir, f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\n')
        dispatch(cfg)
        assert captured_phases["verbose"] is False


class TestUsage:
    """Supported command and config-file usages."""

    def test_config_command_starts_ai_configuration(self, monkeypatch):
        import cli
        called = []
        monkeypatch.setattr(cli, "configure_ai_interactive", lambda: called.append(True))
        monkeypatch.setattr("sys.argv", ["swift-doc", "config"])

        main()

        assert called == [True]

    def test_no_args_prints_usage_and_fails(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["swift-doc"])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        assert "Usage:\n  swift-doc help" in capsys.readouterr().err

    @pytest.mark.parametrize("help_arg", ["help", "-h", "--help"])
    def test_help_prints_short_usage_and_exits_zero(self, help_arg, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["swift-doc", help_arg])
        main()  # no SystemExit
        output = capsys.readouterr().out
        assert "Usage:\n  swift-doc help" in output
        assert "config: set or update per-user AI settings." in output

    def test_extra_args_rejected(self, tmp_path, monkeypatch, capsys):
        cfg = write_config(make_project(tmp_path)[1], 'root_dir = "."\n')
        monkeypatch.setattr("sys.argv", ["swift-doc", cfg, "--ai", "on"])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        captured = capsys.readouterr()
        assert "unexpected arguments" in captured.err
        assert "TOML config" in captured.err

    def test_non_toml_file_argument_rejected(self, tmp_path, monkeypatch, capsys):
        proj = make_project(tmp_path)[0]
        not_toml = proj / "notes.txt"
        not_toml.write_text("hello", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["swift-doc", str(not_toml)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        assert "expected a .toml config file" in capsys.readouterr().err

    def test_toml_extension_is_case_insensitive(self, tmp_path, monkeypatch, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        cfg = cfg_dir / "SWIFT-DOC.TOML"
        cfg.write_text(
            f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\n', encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg)])
        main()
        assert "extract" in captured_phases

    def test_missing_config_file_errors(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["swift-doc", str(tmp_path / "nope.toml")])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        assert "config file not found" in capsys.readouterr().err

    def test_folder_argument_finds_swift_doc_toml(self, tmp_path, monkeypatch, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        write_config(cfg_dir, f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\n')
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        main()
        assert "extract" in captured_phases

    def test_folder_argument_picks_single_other_toml(self, tmp_path, monkeypatch, captured_phases):
        proj, cfg_dir = make_project(tmp_path)
        (cfg_dir / "custom.toml").write_text(
            f'type = "moduledesign"\nroot_dir = {json.dumps(str(proj))}\n', encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        main()
        assert "extract" in captured_phases

    def test_folder_with_default_and_other_toml_is_ambiguous(self, tmp_path, monkeypatch, capsys):
        proj, cfg_dir = make_project(tmp_path)
        write_config(cfg_dir, f'root_dir = {json.dumps(str(proj))}\n')
        (cfg_dir / "other.toml").write_text(
            f'root_dir = {json.dumps(str(proj))}\n', encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        assert "multiple .toml configs" in capsys.readouterr().err

    def test_folder_without_toml_errors(self, tmp_path, monkeypatch, capsys):
        proj = make_project(tmp_path)[0]
        monkeypatch.setattr("sys.argv", ["swift-doc", str(proj)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        assert "no .toml config found in folder" in capsys.readouterr().err

    def test_folder_with_ambiguous_tomls_errors(self, tmp_path, monkeypatch, capsys):
        _, cfg_dir = make_project(tmp_path)
        (cfg_dir / "a.toml").write_text('root_dir = "."\n', encoding="utf-8")
        (cfg_dir / "b.toml").write_text('root_dir = "."\n', encoding="utf-8")
        (cfg_dir / "sub").mkdir()  # nested tomls must not count (first level only)
        (cfg_dir / "sub" / "deep.toml").write_text('root_dir = "."\n', encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "multiple .toml configs" in captured
        assert "a.toml, b.toml" in captured
        assert "deep.toml" not in captured


class TestEndToEnd:
    def test_main_on_small_markdown_project(self, tmp_path, monkeypatch):
        proj = tmp_path / "proj"
        proj.mkdir()
        (proj / "types.h").write_text(
            "typedef struct { int x; int y; } Point;\n",
            encoding="utf-8",
        )
        (proj / "main.c").write_text(
            "int helper(void) { return 2; }\n"
            "Point g_origin;\n"
            "Point a(void) { helper(); return g_origin; }\n",
            encoding="utf-8",
        )
        cfg = tmp_path / "swift-doc.toml"
        cfg.write_text(
            "\n".join([
                'type = "moduledesign"',
                f'root_dir = "{proj.name}"',
                'format = "markdown"',
                'style = "table"',
                'ai = "off"',
                'output_folder = "docs_out"',
                'cache_dir = "cache_out"',
            ]) + "\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["swift-doc", "swift-doc.toml"])
        main()
        docs = tmp_path / "docs_out"
        assert docs.is_dir()
        md_files = glob.glob(str(docs / "*.md"))
        assert md_files, "no markdown docs generated"
        assert any("appendix" in os.path.basename(p) for p in md_files)


class TestKeyboardInterrupt:
    """Ctrl+C is a decision, not a defect: a one-line report, exit 130,
    no traceback — from every entry point, the console exe included."""

    def _ctrl_c(self, tmp_path, monkeypatch, capsys):
        import cli
        cfg = tmp_path / "swift-doc.toml"
        cfg.write_text('type = "archdesign"\n', encoding="utf-8")

        def boom(config_path):
            raise KeyboardInterrupt
        monkeypatch.setattr(cli, "dispatch", boom)
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg)])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 130
        return capsys.readouterr().err

    def test_ctrl_c_exits_gracefully(self, tmp_path, monkeypatch, capsys):
        assert "Interrupted." in self._ctrl_c(tmp_path, monkeypatch, capsys)

    def test_ctrl_c_reports_no_traceback(self, tmp_path, monkeypatch, capsys):
        err = self._ctrl_c(tmp_path, monkeypatch, capsys)
        assert "Traceback" not in err
        assert "KeyboardInterrupt" not in err
