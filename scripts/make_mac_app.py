"""Build "Inventory Agent.app": a Mac app you double-click to open the agent.

    python3 scripts/make_mac_app.py                 # puts it in ~/Applications
    python3 scripts/make_mac_app.py --dest ~/Desktop

The app runs this project's agent with this Mac's Python, so rebuild it if you
move the project folder or switch Python installations. It writes its log to
state/app.log in the project folder.
"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_PNG = ROOT / "inventory_agent" / "web" / "icon.png"
APP_NAME = "Inventory Agent"


def draw_icon(path: Path) -> None:
    """A simple icon: three stacked boxes and a rising line on a blue tile."""
    from PIL import Image, ImageDraw

    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((80, 80, 944, 944), radius=200, fill=(47, 91, 211, 255))
    white, soft = (255, 255, 255, 255), (214, 225, 250, 255)
    for x, y, w in ((250, 600, 220), (500, 600, 220), (375, 400, 220)):
        d.rounded_rectangle((x, y, x + w, y + 190), radius=22, fill=white)
        d.rectangle((x + w // 2 - 18, y, x + w // 2 + 18, y + 70), fill=soft)
    d.line((230, 330, 400, 250, 520, 300, 760, 170), fill=white, width=34, joint="curve")
    d.polygon(((800, 150), (720, 150), (785, 225)), fill=white)
    img.save(path)


def make_icns(png: Path, icns: Path) -> None:
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        src = Image.open(png)
        for s in (16, 32, 128, 256, 512):
            src.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
            src.resize((s * 2, s * 2), Image.LANCZOS).save(iconset / f"icon_{s}x{s}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)


def build(dest: Path) -> Path:
    app = dest / f"{APP_NAME}.app"
    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)

    if not ICON_PNG.exists():
        draw_icon(ICON_PNG)
    make_icns(ICON_PNG, resources / "AppIcon.icns")

    launcher = macos / "inventory-agent"
    launcher.write_text(
        "#!/bin/bash\n"
        "# Opens the Inventory Agent. Built by scripts/make_mac_app.py.\n"
        f'cd "{ROOT}" || exit 1\n'
        "mkdir -p state\n"
        f'exec "{sys.executable}" -m inventory_agent.app >> state/app.log 2>&1\n'
    )
    launcher.chmod(0o755)

    with (app / "Contents" / "Info.plist").open("wb") as f:
        plistlib.dump({
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": "edu.itp4410.inventory-agent",
            "CFBundleVersion": "1.0",
            "CFBundleShortVersionString": "1.0",
            "CFBundleExecutable": "inventory-agent",
            "CFBundleIconFile": "AppIcon",
            "CFBundlePackageType": "APPL",
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
        }, f)
    return app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", default=str(Path.home() / "Applications"))
    parser.add_argument("--redraw-icon", action="store_true")
    args = parser.parse_args()
    if args.redraw_icon or not ICON_PNG.exists():
        draw_icon(ICON_PNG)
    dest = Path(args.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    print(f"Built {build(dest)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
