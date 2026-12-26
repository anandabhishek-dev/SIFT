"""One explicit download step, separate from the offline inference path."""

import hashlib
import os
from pathlib import Path

os.environ.update(
    HF_HUB_DISABLE_TELEMETRY="1",
    HF_HUB_DISABLE_XET="1",
    HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
)
from huggingface_hub import snapshot_download

snapshot_download(
    repo_id="Qdrant/bge-small-en-v1.5-onnx-Q",
    revision="aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    local_dir=Path(__file__).resolve().parents[1] / ".model",
    allow_patterns=[
        "config.json",
        "tokenizer.json",
        "special_tokens_map.json",
        "tokenizer_config.json",
        "model_optimized.onnx",
    ],
)

path = Path(__file__).resolve().parents[1] / ".model/model_optimized.onnx"
if (
    hashlib.sha256(path.read_bytes()).hexdigest()
    != "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431"
):
    path.unlink()
    raise RuntimeError("Unexpected BGE model checksum")
