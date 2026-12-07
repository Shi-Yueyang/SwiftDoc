"""archdesign doc type — fully standalone slice.

Doctype contract for cli dispatch: ``run(config_path, raw_config)``.
Imports only ``shared/`` + stdlib; reuses no moduledesign machinery.
"""

from archdesign.runner import run

__all__ = ["run"]
