"""Keep downloaded models in the project and handle long Windows cache paths."""

import os
import hashlib
from pathlib import Path
import tempfile
import shutil
import uuid


def configure_model_cache():
    default = Path(__file__).resolve().parents[3] / "data" / "retrieval" / "hf-cache"
    path = Path(os.environ.get("HF_HOME", str(default))).expanduser().resolve()
    value = str(path)
    if os.name == "nt":
        normal = value.removeprefix("\\\\?\\")
        if normal.startswith("UNC\\"):
            normal = "\\\\" + normal[4:]
        value = "\\\\?\\UNC\\" + normal[2:] if normal.startswith("\\\\") else "\\\\?\\" + normal
    os.environ["HF_HOME"] = value
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    return str(Path(value) / "hub")


def prepare_model(model, revision, cache):
    """Stage pinned weights at a short real path on Windows (junctions resolve).

    Download cache remains in the project. Local copies/hardlinks can be rebuilt
    from it without downloading weights again, and avoid native MAX_PATH bugs.
    """
    if os.name != "nt" or Path(model).is_dir():
        return model, revision
    from huggingface_hub import HfApi, snapshot_download
    snapshot = None
    if revision:
        candidate = Path(cache) / ("models--" + model.replace("/", "--")) / "snapshots" / revision
        if candidate.is_dir() and any((candidate / name).is_file() for name in
                                      ("model.safetensors", "pytorch_model.bin")):
            snapshot = candidate
    if snapshot is None:
        info = HfApi().model_info(model, revision=revision)
        revision = info.sha
        names = {item.rfilename for item in info.siblings}
        weights = "model.safetensors" if "model.safetensors" in names else "pytorch_model.bin"
        snapshot = Path(snapshot_download(model, revision=revision, cache_dir=cache,
            allow_patterns=["*.json", "*.txt", "*.model", "bpe.codes", weights],
            ignore_patterns=["onnx/*", "openvino/*", ".eval_results/*", "*/.ipynb_checkpoints/*"]))
    key = hashlib.sha256(f"{model}@{revision}".encode("utf-8")).hexdigest()[:16]
    stage = Path(tempfile.gettempdir()) / f"utc-rag-model-{key}"
    stage.mkdir(parents=True, exist_ok=True)
    for source in snapshot.rglob("*"):
        if not source.is_file() or ".tmp" in source.name or any(p.startswith(".") for p in source.relative_to(snapshot).parts):
            continue
        destination = stage / source.relative_to(snapshot)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_file() and destination.stat().st_size == source.stat().st_size:
            continue
        temporary = destination.with_name(destination.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            os.link(source, temporary)
        except OSError:
            shutil.copyfile(source, temporary)
        temporary.replace(destination)
    return str(stage), revision
