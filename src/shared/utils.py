import os
import sys
import platform
from pathlib import Path
from typing import NoReturn

import chardet


def fail(message: str) -> NoReturn:
    """Print a user-facing error to stderr and exit with code 1."""
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def enable_ansi_support():
    """Enable ANSI escape sequence support on Windows."""
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # Enable virtual terminal processing
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)


enable_ansi_support()


def get_default_cache_dir():
    """Get the default cache directory path for the current platform."""
    home = Path.home()
    if platform.system() == "Windows":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "swift-doc" / "Cache"
    elif platform.system() == "Darwin":  # macOS
        return home / "Library" / "Caches" / "swift-doc"
    else:  # Linux and others
        return Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "swift-doc"


ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_CYAN = "\033[36m"
ANSI_GREEN = "\033[32m"


def highlight_message(message, color=ANSI_CYAN):
    if not sys.stderr.isatty():
        return message
    return f"{ANSI_BOLD}{color}{message}{ANSI_RESET}"

def decode_file(raw_data):
    """Automatically decode file content: prioritize UTF-8, then GB18030, and finally detect encoding with chardet."""
    try:
        return raw_data.decode('utf-8')
    except UnicodeDecodeError:
        pass
    try:
        return raw_data.decode('gb18030')
    except UnicodeDecodeError:
        detected = chardet.detect(raw_data)
        encoding = detected.get('encoding', 'utf-8')
        if encoding and encoding.lower() in ('gb2312', 'gbk', 'gb18030'):
            encoding = 'gb18030'
        return raw_data.decode(encoding, errors='ignore')
    
def get_node_text(node):
    return node.text.decode('utf-8')

def find_identifier(node):
    if node.type == 'identifier':
        return node
    for child in node.children:
        result = find_identifier(child)
        if result:
            return result
    return None


def iter_progress(items, label=None, width=24):
    """Yield ``(index, total, item)`` for items, drawing a stderr progress
    bar per step. A missing *label* (or a non-tty stderr) draws nothing —
    iteration is otherwise identical, so callers keep one code path."""
    total = len(items)
    show_progress = label is not None and total > 0 and sys.stderr.isatty()

    for index, item in enumerate(items, start=1):
        if show_progress:
            filled = max(1, int(width * index / total))
            head = ">" if index < total else "="
            bar = "=" * max(0, filled - 1) + head + "." * (width - filled)
            percent = int(index * 100 / total)
            sys.stderr.write(
                "\r"
                f"{ANSI_BOLD}{label:<20}{ANSI_RESET} "
                f"{ANSI_CYAN}[{bar}]{ANSI_RESET} "
                f"{ANSI_GREEN}{percent:>3}%{ANSI_RESET} "
                f"{ANSI_DIM}{index}/{total}{ANSI_RESET}"
            )
            sys.stderr.flush()
        yield index, total, item

    if show_progress:
        sys.stderr.write("\n")
        sys.stderr.flush()


_walk_cache = {}


def collect_source_files(project_dir, extensions):
    """Walk project_dir (or handle a single file) and return files matching any of the given extensions.

    Results are cached per (project_dir, extensions) so multiple calls with the same
    arguments reuse the file list and only log counts once.
    """
    cache_key = (os.path.abspath(project_dir), tuple(extensions))
    if cache_key in _walk_cache:
        return _walk_cache[cache_key]

    files = []
    if os.path.isfile(project_dir):
        if any(project_dir.endswith(ext) for ext in extensions):
            files.append(os.path.abspath(project_dir))
    else:
        for root, _, filenames in os.walk(project_dir):
            for f in filenames:
                if any(f.endswith(ext) for ext in extensions):
                    files.append(os.path.abspath(os.path.join(root, f)))
    files.sort()
    _walk_cache[cache_key] = files

    if files:
        import logging
        logger = logging.getLogger(__name__)
        logger.info("Found %s files (%s)", len(files), ", ".join(extensions))
    return files


def filter_source_files_by_analyse_dirs(source_files, analyse_dirs):
    """Filter *source_files* to only those matching entries in *analyse_dirs*.

    A file matches if its normalised path exactly equals an entry, or if it
    starts with entry + ``os.sep`` (i.e. lives inside a directory entry).
    This mirrors the docgen-phase filter in ``pipeline.py``.
    """
    if not analyse_dirs:
        return source_files
    normalized_dirs = [os.path.abspath(d) for d in analyse_dirs]
    result = []
    for f in source_files:
        norm_f = os.path.normpath(f)
        for nd in normalized_dirs:
            if norm_f == nd or norm_f.startswith(nd + os.sep):
                result.append(f)
                break
    return result


def build_cache_name(project_root: str, doctype: str) -> str:
    """Build a collision-resistant cache file prefix from a project path + doctype.

    Format: parent_basename_hash6_doctype (e.g. ``examples_c_4fd076_moduledesign``).
    The doctype infix is the isolation boundary: two doc types analyzing the
    same tree never read or write the same cache file.
    """
    import hashlib
    abs_path = os.path.abspath(project_root)
    if os.path.isfile(abs_path):
        abs_path = os.path.dirname(abs_path)
    parent = os.path.basename(os.path.dirname(abs_path))
    basename = os.path.basename(abs_path)
    h = hashlib.md5(abs_path.encode()).hexdigest()[:6]
    return f"{parent}_{basename}_{h}_{doctype}"
