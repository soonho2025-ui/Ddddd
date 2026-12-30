"""What can this computer run, and which separation models are installed?

Nothing here downloads anything or imports a heavy framework at start-up. A
model is fetched only after the user asked for it, because it is a few hundred
megabytes and comes from a third-party server. Audio is never uploaded.
"""

from __future__ import annotations

import importlib.util
import os
import ssl
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from ..core.errors import ModelUnavailableError
from ..core.job import Progress
from ..core.paths import user_cache_dir
from ..i18n import tr


@dataclass(frozen=True)
class ModelCard:
    key: str
    backend: str  # torch | onnx
    package: str  # Python module that provides it
    pip: str
    name: str
    license: str
    source: str
    notes: str  # translation key


MODELS: dict[str, ModelCard] = {
    m.key: m
    for m in (
        ModelCard("htdemucs", "torch", "demucs", "demucs", "htdemucs", "MIT",
                  "https://github.com/adefossez/demucs", "model.htdemucs"),
        ModelCard("htdemucs_ft", "torch", "demucs", "demucs", "htdemucs_ft", "MIT",
                  "https://github.com/adefossez/demucs", "model.htdemucs_ft"),
        ModelCard("htdemucs_onnx", "onnx", "demucs_onnx", "demucs-onnx", "htdemucs", "MIT",
                  "https://github.com/StemSplit/demucs-onnx", "model.htdemucs_onnx"),
    )
}  # fmt: skip


def install_hint(card: ModelCard) -> str:
    """How to get the missing package. A packaged program cannot install one."""
    return tr("models.frozen") if getattr(sys, "frozen", False) else tr("models.pip", pip=card.pip)


def installed(card: ModelCard) -> bool:
    return importlib.util.find_spec(card.package) is not None


def _hf_cached(repo: str, filename: str) -> str | None:
    from huggingface_hub import try_to_load_from_cache

    hit = try_to_load_from_cache(repo, filename)
    return hit if isinstance(hit, str) else None


def _own_folder() -> Path:
    return user_cache_dir() / "demucs"


def _in_folder(folder: Path, name: str) -> bool:
    """The folder holds the index of the model and every weight file it names."""
    import yaml

    index = folder / f"{name}.yaml"
    if not index.is_file():
        return False
    sigs = yaml.safe_load(index.read_text(encoding="utf-8"))["models"]
    return all(any(folder.glob(f"{sig}*.th")) for sig in sigs)


def local_repo(name: str) -> Path | None:
    """Folder with the official Demucs weights: copied by the user or fetched by ``download``."""
    given = os.environ.get("SONIC_ULTRA_DEMUCS_DIR")
    folders = [Path(given)] if given else []
    return next((f for f in (*folders, _own_folder()) if _in_folder(f, name)), None)


def _torch_files(name: str) -> tuple[str, list[str]] | None:
    """Repository and file names of a Demucs model; None until its index is cached."""
    import yaml
    from demucs.hf import DEFAULT_NAMESPACE, hf_repo_name

    repo = f"{DEFAULT_NAMESPACE}/{hf_repo_name(name)}"
    index = _hf_cached(repo, f"{name}.yaml")
    if index is None:
        return None
    with open(index, encoding="utf-8") as f:
        return repo, [f"{sig}.safetensors" for sig in yaml.safe_load(f)["models"]]


def onnx_file(name: str) -> str | None:
    """Path of the exported network: in the user's own folder or in the hub cache."""
    from demucs_onnx._hub import MODEL_REGISTRY

    info = MODEL_REGISTRY[name]
    given = os.environ.get("SONIC_ULTRA_DEMUCS_DIR")
    if given and (Path(given) / info.filename_fp32).is_file():
        return str(Path(given) / info.filename_fp32)
    return _hf_cached(info.repo, info.filename_fp32)


def ready(card: ModelCard) -> bool:
    """Package installed and weights on disk."""
    if not installed(card):
        return False
    try:
        if card.backend == "torch":
            if local_repo(card.name) is not None:
                return True
            files = _torch_files(card.name)
            return files is not None and all(_hf_cached(files[0], f) for f in files[1])
        return onnx_file(card.name) is not None
    except Exception:  # a half-installed package must not take the application down
        return False


def status(card: ModelCard) -> str:
    """``ready`` | ``download`` (weights missing) | ``install`` (package missing)."""
    return "ready" if ready(card) else "download" if installed(card) else "install"


def best_model() -> ModelCard | None:
    return next((m for m in MODELS.values() if ready(m)), None)


class _QuietBar:
    """The part of a progress bar the hub library uses. Raises when the user cancels."""

    progress = Progress()

    def __init__(self, total: float | None = None, initial: float = 0, **_kw) -> None:
        self.total, self.n = total, initial

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        pass

    def update(self, n: float = 1) -> None:
        self.n += n
        self.progress.cancel.check()
        if self.total:
            self.progress.report(min(1.0, self.n / self.total))

    def close(self) -> None:
        pass


def _from_hub(repo: str, files: list[str], progress: Progress) -> None:
    from huggingface_hub import constants, hf_hub_download

    # Plain HTTPS reports progress, can be cancelled and fails at once when a
    # firewall blocks it; the chunked transfer retries silently for minutes.
    constants.HF_HUB_DISABLE_XET = True
    for i, f in enumerate(files):
        part = progress.sub(i / len(files), (i + 1) / len(files))
        bar = type("Bar", (_QuietBar,), {"progress": part})
        hf_hub_download(repo, f, token=False, tqdm_class=bar)


def _fetch(url: str, target: Path, progress: Progress) -> None:
    ctx = ssl.create_default_context()
    try:  # some Python installations come without root certificates
        import certifi

        ctx.load_verify_locations(certifi.where())
    except ImportError:
        pass
    with urllib.request.urlopen(url, timeout=30, context=ctx) as r, open(target, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while block := r.read(1 << 20):
            progress.cancel.check()
            f.write(block)
            done += len(block)
            if total:
                progress.report(done / total)
    if total and done != total:
        raise OSError(f"incomplete download: {done} of {total} bytes")


def _from_authors(name: str, progress: Progress) -> None:
    """The original server of the Demucs authors, for networks that block the hub."""
    import yaml
    from demucs.pretrained import REMOTE_ROOT, _parse_remote_files
    from demucs.repo import check_checksum

    urls = _parse_remote_files(REMOTE_ROOT / "files.txt")
    index = (REMOTE_ROOT / f"{name}.yaml").read_text(encoding="utf-8")
    sigs = yaml.safe_load(index)["models"]
    folder = _own_folder()
    folder.mkdir(parents=True, exist_ok=True)
    for i, sig in enumerate(sigs):
        target = folder / urls[sig].rsplit("/", 1)[1]
        if target.exists():
            continue
        part = target.with_suffix(".part")
        try:
            _fetch(urls[sig], part, progress.sub(i / len(sigs), (i + 1) / len(sigs)))
            check_checksum(part, target.stem.rsplit("-", 1)[1])
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
    (folder / f"{name}.yaml").write_text(index, encoding="utf-8")


def download(card: ModelCard, progress: Progress | None = None) -> None:
    """Fetch the weights to this computer. Called only on user request."""
    progress = progress or Progress()
    if not installed(card):
        raise ModelUnavailableError(f"package missing: pip install {card.pip}")
    try:
        if card.backend == "torch":
            from demucs.hf import DEFAULT_NAMESPACE, hf_repo_name

            try:
                repo = f"{DEFAULT_NAMESPACE}/{hf_repo_name(card.name)}"
                _from_hub(repo, [f"{card.name}.yaml"], progress.sub(0, 0.01))
                _from_hub(repo, _torch_files(card.name)[1], progress.sub(0.01, 1))
            except Exception:
                progress.cancel.check()
                _from_authors(card.name, progress)
        else:
            from demucs_onnx._hub import MODEL_REGISTRY

            info = MODEL_REGISTRY[card.name]
            _from_hub(info.repo, [info.filename_fp32], progress)
        progress.report(1.0)
    except Exception as e:
        progress.cancel.check()
        raise ModelUnavailableError(f"download failed: {e}") from e


@dataclass(frozen=True)
class Device:
    key: str  # cuda | mps | cpu | CUDAExecutionProvider (ONNX)
    name: str
    memory_gb: float = 0.0


def devices(backend: str) -> list[Device]:
    """Usable devices, best first. The CPU is always last and always there."""
    out: list[Device] = []
    if backend == "torch" and importlib.util.find_spec("torch"):
        import torch

        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            out.append(Device("cuda", p.name, p.total_memory / 2**30))
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            out.append(Device("mps", "Apple GPU"))
    elif backend == "onnx" and importlib.util.find_spec("onnxruntime"):
        import onnxruntime as ort

        # CoreML is left out: it cannot compile this network ("generic_general_slice:
        # Invalid values", seen on macOS arm64). Macs separate on the CPU, or on the GPU with PyTorch.
        if "CUDAExecutionProvider" in ort.get_available_providers():
            out.append(Device("CUDAExecutionProvider", "NVIDIA GPU"))
    out.append(Device("cpu", "CPU"))
    return out
