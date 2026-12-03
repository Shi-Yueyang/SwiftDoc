"""Shared builders for config/dispatch tests (used by test_cli and runner tests)."""


def make_project(tmp_path):
    """A tmp_path with a real C project dir and a configs dir beside it."""
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.c").write_text("int a(void) { return 1; }\n", encoding="utf-8")
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    return proj, cfg_dir


def write_config(cfg_dir, text, name="swift-doc.toml"):
    path = cfg_dir / name
    path.write_text(text, encoding="utf-8")
    return str(path)
