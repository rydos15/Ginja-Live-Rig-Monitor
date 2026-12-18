"""Copy only the image resources Ginja actually references, not user data."""
from pathlib import Path
import argparse, shutil

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "assets"
ROOT_IMAGES = (
    "Ginja-Rig-Monitor-logo.png", "Ginja Logo.png", "Ginja Head.png",
    "Ableton.png", "OBS.png", "Discord.png", "Event Monitor.png",
    "OBS Background.png", "MIDI Background.png", "Focusrite Background.png",
    "Ableton Background.png", "Discord Background.png", "Focusrite 18i20 New.png",
    "Quantum HD8 New.png", "MC6 Pro Teal.png", "MC6 Pro New.png",
    "Xbox_Controller.png",
)
TUTORIAL_IMAGES = tuple("tutorial/" + name + ".png" for name in
    ("01-trigger", "02-rule", "03-actions", "04-test", "05-notes"))
ALLOWLIST = ROOT_IMAGES + TUTORIAL_IMAGES
ALTERNATIVES = (
    ("Ginja-Rig-Monitor-logo.png", "Ginja Logo.png"),
    ("MC6 Pro Teal.png", "MC6 Pro New.png"),
)

def valid_png(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 30_000_000:
            return False
        with path.open("rb") as stream:
            return stream.read(8) == b"\x89PNG\r\n\x1a\n"
    except OSError:
        return False

def import_images(source, destination=ASSETS):
    source, destination = Path(source), Path(destination)
    if not source.is_dir():
        raise FileNotFoundError(f"Artwork source folder not found: {source}")
    copied = []
    for name in ALLOWLIST:
        item = source / name
        if not valid_png(item):
            continue
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.resolve() != target.resolve():
            shutil.copyfile(item, target)
        copied.append(name)
    return copied

def report_assets(destination=ASSETS):
    present = {name for name in ALLOWLIST if valid_png(destination / name)}
    required = []
    if not any(s in present for s in ALTERNATIVES[0]):
        required.append("Ginja-Rig-Monitor-logo.png OR Ginja Logo.png")
    if "Ginja Head.png" not in present:
        required.append("Ginja Head.png")
    if "Xbox_Controller.png" not in present:
        required.append("Xbox_Controller.png")
    missing = [name for name in ALLOWLIST if name not in present]
    for pair in ALTERNATIVES:
        if any(name in present for name in pair):
            missing = [name for name in missing if name not in pair]
    return required, missing

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("source", nargs="?", type=Path)
    ap.add_argument("--allow-missing-artwork", action="store_true",
                    help="Allow an incomplete private smoke build, not a public release.")
    args=ap.parse_args()
    if args.source:
        print("Imported:", *import_images(args.source), sep="\n  ")
    required, missing=report_assets()
    if missing:
        print("Missing resources (review before release):", *missing, sep="\n  ")
    if required and not args.allow_missing_artwork:
        ap.exit(2, "\nRequired identity artwork missing: " + ", ".join(required) + "\n")
    print("\nArtwork check complete. Verify rights to all public images.")
if __name__=="__main__":
    main()
