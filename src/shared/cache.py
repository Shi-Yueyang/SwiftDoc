"""Cache JSON I/O shared by all document types.

Atomic write (temp file + ``os.replace``) and tolerant load, for the
function and type caches. Cache naming/dir conventions live in
``shared.utils``.
"""

import os
import json
import logging
import tempfile

logger = logging.getLogger(__name__)


# ── function cache I/O ──────────────────────────────────────────────────────

def load_previous_function_cache(output_json_path):
    if os.path.exists(output_json_path):
        try:
            with open(output_json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            data.setdefault("functions", [])
            return data, output_json_path
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to load previous function cache from %s", output_json_path)
    return {"functions": []}, None


def write_function_cache(output_json_path, output_data):
    os.makedirs(os.path.dirname(output_json_path), exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=os.path.dirname(output_json_path), delete=False
    ) as tmp_file:
        json.dump(output_data, tmp_file, indent=2, ensure_ascii=False)
        tmp_path = tmp_file.name
    os.replace(tmp_path, output_json_path)


# ── type cache I/O ──────────────────────────────────────────────────────────

def load_previous_type_cache(cache_path, default_description=""):
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            data.setdefault("description", default_description)
            data.setdefault("type_definitions", {})
            data.setdefault("type_references", {})
            return data, cache_path
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to load previous type cache from %s", cache_path)
    return {"description": default_description, "type_definitions": {}, "type_references": {}}, None


def write_types_cache(cache_path, master_data):
    master_types = master_data.get("type_definitions", {})
    sorted_names = sorted(master_types.keys())
    master_data["type_references"] = {
        name: f"A_{idx+1}" for idx, name in enumerate(sorted_names)
    }
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=os.path.dirname(cache_path), delete=False
    ) as tmp_file:
        json.dump(master_data, tmp_file, indent=2, ensure_ascii=False)
        tmp_path = tmp_file.name
    os.replace(tmp_path, cache_path)
