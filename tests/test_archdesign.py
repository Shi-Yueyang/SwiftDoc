import os
import pytest

import archdesign
from archdesign.config import ARCHDESIGN_CONFIG_TEMPLATE, load_toml
from cli import dispatch, main
from tests.helpers import make_project, write_config


class TestConfig:
    def test_minimal_config_loads(self, tmp_path):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "src"\n')
        config = load_toml(cfg)
        assert config["type"] == "archdesign"
        assert config["root_dir"] == "src"
        assert config["output_folder"] == "out"
        assert config["verbose"] is False
        assert config["views"] == {"FUNCTION": True, "INTERFACE": True, "UTILITIES": True}

    def test_root_dir_required(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err

    def test_unknown_top_level_key_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path, 'type = "archdesign"\nroot_dir = "."\ngroup_by = "file"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "unknown key(s) group_by" in captured
        assert "'archdesign'" in captured

    def test_misrouted_type_rejected(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "moduledesign"\nroot_dir = "."\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "not 'archdesign'" in capsys.readouterr().err

    def test_views_subset_and_defaults(self, tmp_path):
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\n[views]\nFUNCTION = false\n')
        config = load_toml(cfg)
        assert config["views"] == {"FUNCTION": False, "INTERFACE": True, "UTILITIES": True}

    def test_unknown_view_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\n[views]\nMystery = true\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "unknown view(s) Mystery" in capsys.readouterr().err

    def test_non_bool_view_rejected(self, tmp_path, capsys):
        cfg = write_config(
            tmp_path,
            'type = "archdesign"\nroot_dir = "."\n[views]\nFUNCTION = "yes"\n')
        with pytest.raises(SystemExit) as exc:
            load_toml(cfg)
        assert exc.value.code == 1
        assert "views.FUNCTION must be a boolean" in capsys.readouterr().err

    def test_template_round_trips(self, tmp_path):
        cfg = write_config(tmp_path, ARCHDESIGN_CONFIG_TEMPLATE)
        config = load_toml(cfg)
        assert config["type"] == "archdesign"
        assert config["views"]["UTILITIES"] is True


class TestPipeline:
    def test_run_raises_not_implemented(self, tmp_path):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "."\n')
        with pytest.raises(NotImplementedError, match="not implemented"):
            archdesign.run(cfg, {})

    def test_invalid_config_fails_before_pipeline(self, tmp_path, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\n')
        with pytest.raises(SystemExit) as exc:
            archdesign.run(cfg, {})
        assert exc.value.code == 1
        assert "root_dir is required" in capsys.readouterr().err


class TestDispatchIntegration:
    def test_archdesign_gives_friendly_not_implemented(self, tmp_path, captured_phases, capsys):
        cfg = write_config(tmp_path, 'type = "archdesign"\nroot_dir = "."\n')
        with pytest.raises(SystemExit) as exc:
            dispatch(cfg)
        assert exc.value.code == 1
        captured = capsys.readouterr().err
        assert "archdesign" in captured
        assert "not implemented" in captured
        # must have stopped at the stub, not run moduledesign phases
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
        write_config(cfg_dir, f'type = "archdesign"\nroot_dir = {os.path.relpath(str(proj), str(cfg_dir))!r}\n')
        seen = []
        monkeypatch.setattr(archdesign, "run", lambda p, raw: seen.append(p))
        monkeypatch.setattr("sys.argv", ["swift-doc", str(cfg_dir)])
        main()
        assert len(seen) == 1
        assert seen[0].endswith("swift-doc.toml")
