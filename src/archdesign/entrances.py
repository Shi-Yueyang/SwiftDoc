"""Validate configured entrance names against the stage-1 function index.

Strict UX (CLAUDE.md development conventions): anything wrong
here is a loud, immediate ``fail()`` — the run aborts at the first moment
the problem is knowable, so no later stage branches on bad entrances.

Two outcomes, both fatal:
- name absent from the function index → Error with did-you-mean candidates;
- name defined in several translation units → Error asking to clarify.
"""

import difflib

from shared.utils import fail


def validate_entrances(entrances: list[str], records: list[dict],
                       config_path: str) -> None:
    """Abort the run unless every entrance resolves to exactly one file."""
    files_by_name: dict[str, set[str]] = {}
    for record in records:
        files_by_name.setdefault(record["name"], set()).add(record["file"])

    known = sorted(files_by_name)
    for name in entrances:
        files = files_by_name.get(name)
        if files is None:
            near = difflib.get_close_matches(name, known, n=3, cutoff=0.6)
            hint = f" — did you mean {', '.join(near)}?" if near else ""
            fail(f'entrance "{name}" not found in the tree{hint} '
                 f"(config: {config_path})")
        elif len(files) > 1:
            fail(
                f'entrance "{name}" is defined in {len(files)} files: '
                f"{', '.join(sorted(files))} — the name is ambiguous, "
                "rename one or adjust the config"
            )
