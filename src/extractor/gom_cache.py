"""Downloads and caches Jedipedia's `gom.js` class/field/enum name mapping."""

from __future__ import annotations

import urllib.request
from pathlib import Path

from extractor.config import GOM_JS_URL
from extractor.gom.gom import parse_gom_js
from extractor.hashlist import hash_list_is_stale, refresh_or_keep, replace_saved_list

GOM_JS_FILENAME = "gom.js"


def ensure_jedipedia_gom_js(
    cache_dir: Path,
    *,
    force_download: bool = False,
    url: str = GOM_JS_URL,
) -> Path:
    """Download and cache Jedipedia's gom.js name map."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    js_path = cache_dir / GOM_JS_FILENAME

    should_download = (
        force_download or not js_path.exists() or hash_list_is_stale(js_path, url)
    )
    if should_download:

        def refresh() -> None:
            new_path = js_path.with_name(js_path.name + ".new")
            with urllib.request.urlopen(url, timeout=120) as response:
                new_path.write_bytes(response.read())
            replace_saved_list(new_path, js_path, has_names=any(parse_gom_js(new_path).values()))

        refresh_or_keep(js_path, refresh)

    return js_path
