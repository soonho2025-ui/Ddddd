# PyInstaller recipe:  pyinstaller packaging/sonic_ultra.spec
#
# Set SONIC_ULTRA_WITH_AI=onnx or =torch to include a separation backend that is
# installed in the build environment (the model weights are never included).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
ICONS = ROOT / "packaging" / "icons"
sys.path.insert(0, str(ROOT / "src"))

datas = [(str(ROOT / "src" / "sonic_ultra" / "assets"), "sonic_ultra/assets")]
# Numba stores compiled code next to a source stamp, so it wants to see these files.
for folder in ("analysis", "core", "dsp"):
    datas.append((str(ROOT / "src" / "sonic_ultra" / folder / "*.py"), f"sonic_ultra/{folder}"))
datas += collect_data_files("librosa")
binaries, hidden = [], ["sonic_ultra.cli"]

extra = {"onnx": ["demucs_onnx", "onnxruntime", "huggingface_hub"], "torch": ["demucs", "torch", "huggingface_hub"]}
for package in extra.get(os.environ.get("SONIC_ULTRA_WITH_AI", ""), []):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
without = [] if os.environ.get("SONIC_ULTRA_WITH_AI") == "torch" else ["torch", "torchaudio", "demucs"]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=[*without, "matplotlib", "tkinter", "IPython", "pytest", "PIL", "pandas"],
)
pyz = PYZ(a.pure)
icon = {"win32": "sonic-ultra.ico", "darwin": "sonic-ultra.icns"}.get(sys.platform)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="SONIC ULTRA AI",
    console=False,
    icon=str(ICONS / icon) if icon and (ICONS / icon).exists() else None,
)
programs = [exe]
if sys.platform == "win32":  # a windowed program cannot print; this one can
    programs.append(EXE(pyz, a.scripts, exclude_binaries=True, name="sonic-ultra-cli", console=True, icon=str(ICONS / icon)))
bundle = COLLECT(*programs, a.binaries, a.datas, name="SONIC ULTRA AI")
if sys.platform == "darwin":
    app = BUNDLE(
        bundle,
        name="SONIC ULTRA AI.app",
        icon=str(ICONS / "sonic-ultra.icns") if (ICONS / "sonic-ultra.icns").exists() else None,
        bundle_identifier="ai.sonicultra.desktop",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleDocumentTypes": [{"CFBundleTypeName": "Audio", "CFBundleTypeRole": "Editor", "LSItemContentTypes": ["public.audio"]}],
        },
    )
