"""What can this computer run, and which separation models are installed?

Nothing here downloads anything or imports a heavy framework at start-up. A
model is fetched only after the user asked for it, because it is a few hundred
megabytes and comes from a third-party server. Audio is never uploaded.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from ..core.errors import ModelUnavailableError
from ..core.job import Progress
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


def local_repo() -> Path | None:
    """Folder with manually downloaded Demucs weights, for computers without internet."""
    p = os.environ.get("SONIC_ULTRA_DEMUCS_DIR")
    return Path(p) if p and Path(p).is_dir() else None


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


def ready(card: ModelCard) -> bool:
    """Package installed and weights on disk."""
    if not installed(card):
        return False
    try:
        if card.backend == "torch":
            if local_repo() is not None:
                return True
            files = _torch_files(card.name)
            return files is not None and all(_hf_cached(files[0], f) for f in files[1])
        from demucs_onnx._hub import MODEL_REGISTRY

        info = MODEL_REGISTRY[card.name]
        return _hf_cached(info.repo, info.filename_fp32) is not None
    except Exception:  # a half-installed package must not take the application down
        return False


def status(card: ModelCard) -> str:
    """``ready`` | ``download`` (weights missing) | ``install`` (package missing)."""
    return "ready" if ready(card) else "download" if installed(card) else "install"


def best_model() -> ModelCard | None:
    return next((m for m in MODELS.values() if ready(m)), None)


def download(card: ModelCard, progress: Progress | None = None) -> None:
    """Fetch the weights into the Hugging Face cache. Called only on user request."""
    progress = progress or Progress()
    if not installed(card):
        raise ModelUnavailableError(f"package missing: pip install {card.pip}")
    try:
        from huggingface_hub import hf_hub_download

        if card.backend == "torch":
            from demucs.hf import DEFAULT_NAMESPACE, hf_repo_name

            repo = f"{DEFAULT_NAMESPACE}/{hf_repo_name(card.name)}"
            hf_hub_download(repo, f"{card.name}.yaml")
            files = _torch_files(card.name)[1]
        else:
            from demucs_onnx._hub import MODEL_REGISTRY

            info = MODEL_REGISTRY[card.name]
            repo, files = info.repo, [info.filename_fp32]
        for i, f in enumerate(files):
            progress.report(i / len(files))
            hf_hub_download(repo, f)
        progress.report(1.0)
    except ModelUnavailableError:
        raise
    except Exception as e:
        progress.cancel.check()
        raise ModelUnavailableError(f"download failed: {e}") from e


@dataclass(frozen=True)
class Device:
    key: str  # cuda | mps | cpu | an ONNX Runtime provider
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

        have = ort.get_available_providers()
        for key, name in (("CUDAExecutionProvider", "NVIDIA GPU"), ("CoreMLExecutionProvider", "Apple CoreML")):
            if key in have:
                out.append(Device(key, name))
    out.append(Device("cpu", "CPU"))
    return out
