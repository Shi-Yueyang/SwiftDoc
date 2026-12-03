"""archdesign generation pipeline — NOT IMPLEMENTED.

Planned: walk ``root_dir``, partition sources into the configured views
(FUNCTION / INTERFACE / UTILITIES), and emit one architecture-design
document. Until the document shape is specced, ``run()`` raises
``NotImplementedError``; cli turns that into a friendly failure.
"""


def run(config_path: str, config: dict) -> None:
    """Generate the archdesign document from a validated *config*."""
    raise NotImplementedError(
        "document type 'archdesign' is a scaffold and not implemented yet "
        f"(config parsed OK: {config_path})"
    )
