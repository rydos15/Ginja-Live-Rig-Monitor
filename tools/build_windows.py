"""Create a native Windows one-directory release ZIP + SHA-256. Not a publisher."""
from pathlib import Path
import argparse, datetime, hashlib, importlib.metadata as metadata, json, os, platform, shutil, subprocess, sys, tempfile, zipfile
from import_assets import import_images, report_assets, ASSETS, ALLOWLIST

ROOT = Path(__file__).resolve().parents[1]

def run(*args, **kw):
    print("> " + " ".join(map(str,args)), flush=True)
    return subprocess.run([str(arg) for arg in args], check=True, **kw)

def zip_folder(folder, target):
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                archive.write(p, p.relative_to(folder.parent).as_posix())
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("ZIP integrity check failed")

def copy_notices(destination):
    """Collect bundled distribution notices without copying local settings."""
    destination.mkdir(parents=True, exist_ok=True)
    inventory = {}
    for distribution in metadata.distributions():
        name=distribution.metadata.get("Name") or "unknown"
        safe="".join(c for c in name if c.isalnum() or c in "._-")[:100]
        if safe in ("", ".", ".."):
            continue
        inventory[name]=distribution.version
        for path in distribution.files or []:
            parts=path.parts
            if not any(i.endswith(".dist-info") for i in parts):
                continue
            if not (any(part.lower()=="licenses" for part in parts)
                    or path.name.lower().startswith(("license","copying","notice"))):
                continue
            original=Path(distribution.locate_file(path))
            if original.is_file() and original.stat().st_size<15_000_000:
                relative=Path(*[x for x in parts if x not in ("..", ".")])
                target=destination/safe/relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original,target)
    return dict(sorted(inventory.items(),key=lambda p:p[0].lower()))

def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--assets",type=Path)
    p.add_argument("--allow-missing-artwork",action="store_true")
    args=p.parse_args()
    if sys.platform!="win32" or platform.machine().lower() not in ("amd64","x86_64") or sys.maxsize<2**32:
        p.exit(2,"Build on 64-bit Windows with x64 Python. PyInstaller is not a cross-compiler.\n")
    if args.assets:
        print("Imported artwork:", ", ".join(import_images(args.assets)))
    required, missing=report_assets()
    if missing:
        print("Missing optional/alternate artwork:", ", ".join(missing))
    if required and not args.allow_missing_artwork:
        p.exit(2,"Required logo/icon files missing: "+", ".join(required)+"\n")
    # Reject unexpected payloads rather than accidentally bundling local content.
    present={f.relative_to(ASSETS).as_posix() for f in ASSETS.rglob("*") if f.is_file()}
    extra=present-set(ALLOWLIST)
    if extra:
        p.exit(2,"Unexpected runtime files under src/assets. Remove or review: "+", ".join(sorted(extra))+"\n")
    version=(ROOT/"VERSION").read_text().strip()
    build=ROOT/"build"; build.mkdir(exist_ok=True)
    icon=build/"Ginja.ico"
    if icon.exists():
        icon.unlink()
    if (ASSETS/"Ginja Head.png").exists():
        from PIL import Image
        with Image.open(ASSETS/"Ginja Head.png") as image:
            # Fit rather than deform the approved artwork.
            image=image.convert("RGBA");image.thumbnail((256,256),Image.Resampling.LANCZOS)
            canvas=Image.new("RGBA",(256,256));canvas.alpha_composite(image,((256-image.width)//2,(256-image.height)//2))
            canvas.save(icon,sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    run(sys.executable,"-m","pip","check",cwd=ROOT)
    run(sys.executable,"-m","unittest","discover","-s","tests","-v",cwd=ROOT)
    run(sys.executable,"-m","PyInstaller","--clean","--noconfirm","--distpath",ROOT/"dist","--workpath",build/"pyinstaller",ROOT/"Ginja.spec",cwd=ROOT)
    app=ROOT/"dist"/"Ginja"; exe=app/"Ginja.exe"
    with exe.open("rb") as f:
        if f.read(2)!=b"MZ":
            raise RuntimeError("Expected Windows PE executable")
    # Verify the actual frozen helper; no UI, no machine-specific JSON in the release.
    with tempfile.TemporaryDirectory(prefix="ginja-build-check-") as tmp:
        result=Path(tmp)/"audio.json"
        run(exe,"--audio-discovery-file",result,cwd=app,timeout=30)
        data=json.loads(result.read_text(encoding="utf-8"))
        if not isinstance(data.get("devices"),list) or not isinstance(data.get("hosts"),list):
            raise RuntimeError("Frozen audio probe did not return expected schema")
    for src,name in [(ROOT/"LICENSE","LICENSE.txt"),(ROOT/"THIRD_PARTY_NOTICES.md","THIRD_PARTY_NOTICES.md"),(ROOT/"docs"/"INSTALL.md","INSTALL.md"),(ROOT/"CHANGELOG.md","CHANGELOG.md")]:
        shutil.copyfile(src,app/name)
    dependencies=copy_notices(app/"third-party-licenses")
    (app/"BUILD_INFO.json").write_text(json.dumps({
        "version":version,"platform":"Windows x64","python":platform.python_version(),
        "built_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "dependencies":dependencies,"frozen_audio_probe":"passed",
        "manual_windows_acceptance":"required","missing_artwork":missing,
        "private_smoke_only":bool(args.allow_missing_artwork or required),
    },indent=2),encoding="utf-8")
    out=ROOT/"release";out.mkdir(exist_ok=True)
    name=f"Ginja-{version}-Windows-x64"+("-PRIVATE-SMOKE" if args.allow_missing_artwork else "")+".zip"
    target=out/name
    zip_folder(app,target)
    (out/(name+".sha256")).write_text(sha256_file(target)+"  "+name+"\n",encoding="ascii")
    print("\nCREATED",exe,"\n",target,"\n",target.with_name(name+".sha256"))
    print("Run Windows acceptance checklist and review artwork, source/license obligations, and private data before publishing.")
if __name__=="__main__":
    main()
