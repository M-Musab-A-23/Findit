# Recipe for the packaged app. Run it through scripts/build.ps1.
import os
from pathlib import Path

from PyInstaller.utils.hooks import get_package_paths

ROOT = Path(SPECPATH).parents[1]
WINDOWS = os.name == "nt"
ICON = str(ROOT / "scripts/windows/findit.ico") if WINDOWS else None

datas = [(str(ROOT / "findit.toml"), "."), (str(ROOT / "web/dist"), "web/dist"),
         (str(ROOT / "docs/third-party-notices.md"), "docs")]
# The isolated parser for Documents runs these files with its own Python, so it needs their source.
for source in (ROOT / "findit").rglob("*"):
    if source.suffix in {".py", ".sql"}:
        datas.append((str(source), str(source.relative_to(ROOT).parent)))
for name in ("pypdf", "defusedxml"):
    folder = Path(get_package_paths(name)[1])
    for source in folder.rglob("*.py"):
        datas.append((str(source), str(Path("packages") / name / source.relative_to(folder).parent)))

options = dict(
    pathex=[str(ROOT)], datas=[], binaries=[], hookspath=[], runtime_hooks=[],
    excludes=["tkinter", "_pytest", "pytest", "httpx", "httpcore", "certifi", "pygments", "PIL", "numpy", "setuptools", "pip",
              "cryptography", "websockets", "watchfiles", "uvloop", "httptools", "yaml", "dotenv"],
)
app = Analysis([str(ROOT / "findit/desktop.py")], **(options | {
    "datas": datas,
    "hiddenimports": ["uvicorn.loops.asyncio", "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on", "python_multipart"]}))
reader = Analysis([str(ROOT / "findit/files/reader.py")], **options)


def program(analysis, name, **kwargs):
    return EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name=name, icon=ICON, upx=False, **kwargs)


COLLECT(
    program(app, "Findit", console=False, version=str(ROOT / "scripts/windows/version.txt") if WINDOWS else None),
    # Keeps its input and output streams, which a program without a console may not have. Findit starts it hidden.
    program(reader, "findit-reader", console=True),
    app.binaries, app.datas, reader.binaries, reader.datas, name="Findit", upx=False,
)
