"""archdesign doc type — scaffold, fully standalone.

Doctype contract for cli dispatch: ``run(config_path, raw_config)``.
Imports only ``shared/`` + stdlib; reuses no moduledesign machinery.
"""

from archdesign import pipeline
from archdesign.config import load_toml

__all__ = ["run"]


def run(config_path: str, raw_config: dict) -> None:
    """Validate the archdesign config, then hand off to the pipeline.

    Raises ``NotImplementedError`` (cli turns it into a friendly failure)
    until the document shape is specced.
    """
    config = load_toml(config_path)
    pipeline.run(config_path, config)
