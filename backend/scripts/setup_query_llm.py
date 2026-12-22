"""Install a pinned, portable llama.cpp runtime and GGUF inside project data."""

import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[2]
DESTINATION = ROOT / "backend/data/retrieval/llm"
RELEASE = "b13578"
ASSET = f"llama-{RELEASE}-bin-win-vulkan-x64.zip"
REPOSITORY = "bartowski/Qwen2.5-3B-Instruct-GGUF"
REVISION = "f302c64a2269a69fb27b2f9473b362f5bb8e78d8"
MODEL_FILE = "Qwen2.5-3B-Instruct-Q4_K_M.gguf"


def fetch_json(url):
    with urlopen(Request(url, headers={"User-Agent": "utc-rag-local-llm-setup"}), timeout=60) as response:
        return json.load(response)


def download(url, destination, expected_hash, size=None):
    if not expected_hash or len(expected_hash) != 64:
        raise ValueError("A published SHA256 is required")
    if destination.exists():
        with destination.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest == expected_hash:
            print(f"Verified existing {destination.name}", flush=True)
            return
        raise ValueError(f"Existing file failed verification: {destination.name}")
    temporary = destination.with_suffix(destination.suffix + ".part")
    if size and size > 256 * 1024**2:
        # Range requests resume an interrupted contiguous prefix and download the
        # remaining independent pieces in parallel. Final SHA256 covers all bytes.
        offset = temporary.stat().st_size if temporary.exists() else 0
        if offset > size:
            raise ValueError("Partial download exceeds expected size")
        pieces = []
        for start in range(offset, size, 32 * 1024**2):
            end = min(size, start + 32 * 1024**2) - 1
            pieces.append((start, end, destination.with_suffix(f".piece-{start}")))

        def fetch_piece(piece):
            start, end, path = piece
            if path.exists() and path.stat().st_size == end - start + 1:
                return
            request = Request(url, headers={"Range": f"bytes={start}-{end}"})
            with urlopen(request, timeout=120) as response, path.open("wb") as output:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                    raise ValueError("Server did not honor the download range")
                while block := response.read(1024 * 1024):
                    output.write(block)
            if path.stat().st_size != end - start + 1:
                raise ValueError("Incomplete download range")

        print(f"Downloading {destination.name}: resuming at {offset / 1024**2:.0f}/{size / 1024**2:.0f} MiB", flush=True)
        completed = offset
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(fetch_piece, piece): piece for piece in pieces}
            for future in as_completed(futures):
                future.result()
                start, end, _ = futures[future]
                completed += end - start + 1
                print(f"  {completed / 1024**2:.0f} MiB ready", flush=True)
        with temporary.open("ab") as output:
            for _, _, path in pieces:
                with path.open("rb") as source:
                    while block := source.read(1024 * 1024):
                        output.write(block)
        with temporary.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != expected_hash:
            raise ValueError(f"Download SHA256 mismatch: {destination.name}")
        temporary.replace(destination)
        for _, _, path in pieces:
            path.unlink()
        print(f"Verified {destination.name}: {expected_hash}", flush=True)
        return
    digest, count, last = hashlib.sha256(), 0, time.monotonic()
    with urlopen(url, timeout=120) as response, temporary.open("wb") as output:
        total = int(response.headers.get("Content-Length", 0))
        print(f"Downloading {destination.name} ({total / 1024**2:.0f} MiB)", flush=True)
        while block := response.read(1024 * 1024):
            output.write(block)
            digest.update(block)
            count += len(block)
            if time.monotonic() - last >= 10:
                print(f"  {count / 1024**2:.0f} MiB downloaded", flush=True)
                last = time.monotonic()
    if digest.hexdigest() != expected_hash:
        raise ValueError(f"Download SHA256 mismatch: {destination.name}")
    temporary.replace(destination)
    print(f"Verified {destination.name}: {expected_hash}", flush=True)


def main():
    DESTINATION.mkdir(parents=True, exist_ok=True)
    release = fetch_json(f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{RELEASE}")
    asset = next(item for item in release["assets"] if item["name"] == ASSET)
    asset_hash = asset["digest"].removeprefix("sha256:")
    archive = DESTINATION / ASSET
    download(asset["browser_download_url"], archive, asset_hash)
    runtime = DESTINATION / "runtime"
    runtime.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            target = (runtime / entry.filename).resolve()
            if not target.is_relative_to(runtime.resolve()):
                raise ValueError("Unsafe archive path")
        package.extractall(runtime)
    model = fetch_json(f"https://huggingface.co/api/models/{REPOSITORY}/revision/{REVISION}?blobs=true")
    details = next(item for item in model["siblings"] if item["rfilename"] == MODEL_FILE)
    model_hash = details["lfs"]["sha256"]
    download(f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{MODEL_FILE}",
             DESTINATION / MODEL_FILE, model_hash, details["lfs"]["size"])
    provenance = {"runtime_release": RELEASE, "runtime_asset": ASSET,
        "runtime_sha256": asset_hash, "model_repository": REPOSITORY,
        "model_revision": REVISION, "model_file": MODEL_FILE, "model_sha256": model_hash}
    (DESTINATION / "installation.json").write_text(
        json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print("Portable local LLM installation complete.", flush=True)


if __name__ == "__main__":
    main()
