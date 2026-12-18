# GINJA 2.0.0 — start here

This folder is the release source candidate, not a precompiled Windows binary.
Keep your original working build as a backup.

## On your current Windows PC

1. Extract this repository to a new folder, for example
   `C:\Ginja Development\Ginja-2.0.0`.
2. Open that folder in File Explorer. Type `powershell` in the address bar and
   press Enter.
3. Run this command (it uses the existing Ginja Python installation and imports
   recognized graphics from your Desktop Ginja Midi folder by default):

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Ginja.ps1
   ```

   The first build will download Python dependencies into a separate environment.
   If you moved your graphics, supply `-AssetSource "C:\path\to\graphics"`.
4. Open `dist\Ginja\Ginja.exe`. Keep the adjacent `_internal` directory with it.
   Allow startup to complete. Validate the app using [the checklist](docs/VALIDATION.md).
5. After validating the executable, review the licenses and artwork permissions.
   Commit the reviewed source and docs into your existing repository. Attach
   the generated `release\Ginja-2.0.0-Windows-x64.zip` and matching
   `.sha256` file to the GitHub Release, not to Git history.

For the complete process, see [Build and publish](docs/BUILD_AND_PUBLISH.md).
Do not tag this candidate as a verified stable Windows release until you test it.

## Your launch materials

- [Visual release brief (PDF)](docs/GINJA_2.0_Release_Brief.pdf)
- [Release notes](docs/RELEASE_NOTES_v2.0.0.md)
- [Engineering case study](docs/ENGINEERING_CASE_STUDY.md)
- [LinkedIn announcement](docs/LINKEDIN_ANNOUNCEMENT.md)
- [90-second video plan](docs/VIDEO_PRODUCTION_PLAN.md)

Current graphic previews contain simulated hardware values. Use your actual
Windows screenshots and recording to replace those previews for the public launch.
Application source is GPL-3.0-only. Your personal branding is separately reserved.
