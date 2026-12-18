# Build and publish v2.0.0

## Assemble the source on your Windows PC

Keep the last working V6 build untouched. Extract this candidate into a separate
folder, e.g. `C:\Ginja Development\Ginja-2.0.0`.

Open PowerShell in this folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Ginja.ps1
```

Default input paths match the author's existing setup: Python in
`C:\Ginja Development\.venv\Scripts\python.exe`; graphics in
`%USERPROFILE%\Desktop\Ginja Midi`. To change paths:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Ginja.ps1 -PythonExe "C:\Ginja Development\.venv\Scripts\python.exe" -AssetSource "$env:USERPROFILE\Desktop\Ginja Midi"
```

The script creates a separate .build-venv, installs declared runtime/build
requirements and runs release checks. The import script copies only an explicit
allowlist of original PNGs (including tutorial images). It does not copy old source,
settings, logs, virtual environments, OBS credentials or previous binary folders.

If the environment already contains all required dependencies, including PyInstaller
and Pillow, add `-UseExistingEnvironment` to skip creating/installing a build venv.
Use `python tools/import_assets.py "C:\path\to\Ginja Midi"` to import separately.
If you previously imported artwork, specify `-AssetSource .\src\assets`.
Missing identity artwork stops the normal build; missing optional assets are printed.
Review and restore optional artwork before a public release. A private smoke package
can be built with `-AllowMissingArtwork` (clearly marked in its ZIP filename).

## Outputs after a successful Windows build

```
dist/Ginja/Ginja.exe
dist/Ginja/_internal/...
release/Ginja-2.0.0-Windows-x64.zip
release/Ginja-2.0.0-Windows-x64.zip.sha256
```

The build checks PyInstaller output for a Windows PE header and runs the actual
frozen audio-discovery file probe, verifies the ZIP and computes SHA-256. The
distribution includes the exact installed package versions in BUILD_INFO.json and
collected dependency notices. These checks do not replace GUI/hardware testing.

## GitHub workflow

1. Run the entire [validation checklist](VALIDATION.md), including a clean Windows
   machine without Python. Record failures and fix before tagging. Test hardware
   with directions, resizing, mixer read/write, weather and active MIDI/OBS outputs.
2. Review the [license and public artwork checklist](../THIRD_PARTY_NOTICES.md).
   Confirm the Qt/PyQt distribution/source obligations and redistribution permissions
   of brand images and any embedded third-party images or footage. Ensure all
   corresponding source and build scripts for the shipped GPL-covered binary
   are available under applicable licenses.
3. Review all screenshots and docs. Keep location, credentials, device identifiers,
   local paths, user names, logs and key feedback private unless intentionally sanitized.
4. In GitHub Desktop, add the repository root (or copy its reviewed tracked files into
   the existing Ginja repo on a new branch); do not copy the `.git` directory from
   another project. Compare diffs and preserve the first release's Git history.
   Commit source, approved runtime artwork, README, license, docs and build tooling.
   Exclude `.build-venv`, `dist`, `release`, user logs and local settings via .gitignore.
5. Push the branch, merge after review. The included manual **Windows x64 release
   candidate** GitHub Actions workflow can also generate an artifact from the repo
   after approved assets are committed. It does not publish a release automatically.
6. Create GitHub Release, tag `v2.0.0` on the tested commit; use
   [the drafted release text](RELEASE_NOTES_v2.0.0.md). Keep draft/pre-release
   until all required acceptance checks pass. Attach the Windows x64 ZIP and
   SHA-256 file generated from that exact commit. Do not put the bulky EXE/runtime in Git history.
7. Download the uploaded ZIP yourself and verify the hash and launch again. Verify
   code source revision, license, build info, and release assets match. Promote the
   release when ready. Retain the previous release for rollback.

PyInstaller produces native platform-specific builds. This package was authored in
a Linux workspace and has **not** been compiled into a Windows executable there.
The Windows commands above complete that gate. GitHub Actions is optional; running
the local script first is the most direct route for hardware acceptance.
