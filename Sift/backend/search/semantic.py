"""Local BGE using FastEmbed. No network access or downloads on the request path."""

import hashlib
import logging
import os
import threading
from collections import OrderedDict
from pathlib import Path

logger = logging.getLogger(__name__)
MODEL = "BAAI/bge-small-en-v1.5"
ROOT = Path(__file__).resolve().parents[2]


class Semantic:
    def __init__(self, enabled=True):
        self.model = None
        self.vectors = OrderedDict()
        self.lock = threading.Lock()
        path = Path(os.environ.get("SIFT_MODEL_DIR", ROOT / ".model"))
        if not enabled or not (path / "model_optimized.onnx").is_file():
            return
        try:
            os.environ.update(
                HF_HUB_OFFLINE="1",
                HF_HUB_DISABLE_TELEMETRY="1",
                DO_NOT_TRACK="1",
                TOKENIZERS_PARALLELISM="false",
            )
            import onnxruntime

            onnxruntime.disable_telemetry_events()
            from fastembed import TextEmbedding

            self.model = TextEmbedding(
                MODEL,
                specific_model_path=str(path),
                local_files_only=True,
                threads=2,
                providers=["CPUExecutionProvider"],
            )
        except Exception as exc:
            logger.warning(
                "Local embedding unavailable (%s). Using BM25.", type(exc).__name__
            )

    def __call__(self, query, docs):
        if not self.model or not docs:
            return None
        try:
            import numpy as np

            with self.lock:
                q = np.array(next(iter(self.model.query_embed(query))))
                keys = [hashlib.sha256(x.encode()).digest() for x in docs]
                missing = {
                    k: x
                    for k, x in zip(keys, docs, strict=False)
                    if k not in self.vectors
                }
                # Bucketing reduces padding, caching avoids recomputing unchanged source vectors.
                if missing:
                    ordered = sorted(missing, key=lambda k: len(missing[k]))
                    values = self.model.passage_embed(
                        [missing[k] for k in ordered], batch_size=4
                    )
                    self.vectors.update(zip(ordered, values, strict=False))
                d = np.stack([self.vectors[k] for k in keys])
                for k in keys:
                    self.vectors.move_to_end(k)
                while len(self.vectors) > 1500:
                    self.vectors.popitem(last=False)
            return (
                (d @ q)
                / np.maximum(np.linalg.norm(d, axis=1) * np.linalg.norm(q), 1e-9)
            ).tolist()
        except Exception:
            logger.warning("Could not compute local vectors, using lexical ranking.")
            return None
