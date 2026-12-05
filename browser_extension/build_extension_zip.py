"""Build the unpacked Complaint Warrior extension distribution ZIP."""
import json
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "chrome"
VERSION = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))["version"]
ROOT = f"complaint-warrior-extension-{VERSION}"
OUTPUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / f"{ROOT}.zip"

with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(SOURCE.iterdir()):
        if path.is_file() and not path.name.startswith("."):
            archive.write(path, f"{ROOT}/{path.name}")
    archive.write(HERE / "INSTALL.md", f"{ROOT}/INSTALL.md")

print(OUTPUT)

