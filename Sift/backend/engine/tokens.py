"""Use local cl100k ranks, never fetch token data while serving a query."""

import hashlib
import os
import tempfile
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def codec():
    url = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
    path = Path(
        os.getenv("TIKTOKEN_CACHE_DIR")
        or os.getenv("DATA_GYM_CACHE_DIR")
        or Path(tempfile.gettempdir()) / "data-gym-cache"
    )
    if (path / hashlib.sha1(url.encode()).hexdigest()).exists():
        try:
            import tiktoken

            return tiktoken.get_encoding("cl100k_base")
        except (ImportError, ValueError, OSError, RuntimeError):
            return None
    return None


def count(text):
    enc = codec()
    return len(enc.encode_ordinary(text)) if enc else (len(text) + 3) // 4


def method():
    return "cl100k_base" if codec() else "estimate_chars_div_4"
