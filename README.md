<div align="center">

<img src="docs/media/v1_brand_mark.png" width="150" alt="GINJA brand mark">

# GINJA — Live Rig Monitor

### 2.0.0 · Windows Control Center

**Your workflow. In view.**

Monitor. Troubleshoot. Integrate. Automate.

[Download 2.0](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/v2.0.0) · [What's new](#whats-new-in-20) · [Install](#install) · [Engineering case study](docs/ENGINEERING_CASE_STUDY.md)

</div>

![Ginja 2.0: modular workspace and connected control](docs/media/Ginja_2.0_Release_01_Workspace.png)

*Product preview — interface captures use illustrative device readings.*

## Watch the product showcases

https://github.com/user-attachments/assets/f9f4d8d0-0abe-4168-a49c-eb35bc3d5b73



[![Watch Ginja 2.0 — Windows Control Center](docs/media/Ginja_2.0_Video_Cover.png)](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/v2.0.0)

**[Watch / Download — Ginja 2.0](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/v2.0.0)**  
The next chapter: a modular workspace, controller support and expanded device diagnostics.
The 90-second showcase uses the original branding and animated application-rendered previews.

**[Original showcase — From Studio To Stage](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/showcase-v1)**  
See the original studio and live-performance workflows that inspired Ginja.

https://github.com/user-attachments/assets/5513752c-b422-45b7-8ff4-940820663562

## From studio to stage. From monitoring to connected control.

A live rig depends on hardware, software, input devices and services working together.
Ginja began as a way to see the state of that rig and orchestrate MIDI commands.
Version 2.0 expands it into a modular Windows control center, with independent
floating monitors, hardware diagnostics, device feedback and configurable actions.

Ginja is an independent portfolio project built around my own studio and Windows
workflows. I extended a Morningstar MC6 Pro using two Omniports and sixteen additional
physical buttons in a 3D-printed resistor-ladder setup; programmed the hardware; and
configured Ginja to match its CC messages to coordinated actions. The objective is to demonstrate practical system integration, iterative
product development and troubleshooting rather than promise support for every device.

## What's new in 2.0

| Workspace | Connected devices | Integration |
|---|---|---|
| Basic / Advanced and Simple / Detailed views | Xbox button, trigger and stick feedback | MIDI CC, notes and program changes |
| Ten selectable dashboard modules | Bluetooth devices and optional battery readings | Configurable MIDI / OBS action sequences |
| Dock, split, pin and close individual monitors | Opt-in keyboard and mouse feedback | Explicitly armed Xbox button-to-MIDI / OBS rules |
| Popout scale 50–225%; values-only display | Windows playback and mic mixer | OBS, Ableton and Discord status |
| Align to four screen edges; save and recall | Wi-Fi status and supported link readings | Event monitor, session reports and troubleshooting |
| Clock, forecast and main-window size presets | CPU, RAM, GPU and VRAM | Local settings and configurable views |

![From the original Xbox teaser to the 2.0 controller module](docs/media/Ginja_2.0_Release_02_Roadmap.png)

*The original release announced Xbox support as an upcoming feature. This release
implements controller monitoring through XInput and a Windows.Gaming.Input fallback.
Preview values are illustrative; hardware support depends on drivers and device APIs.*

## Install

**Windows 10/11 · x64 · portable distribution**

1. Open this repository's **Releases** section and select version **v2.0.0**.
2. Download the Windows x64 ZIP and its matching SHA-256 checksum.
3. Verify the hash using PowerShell:
   ```powershell
   Get-FileHash .\Ginja-2.0.0-Windows-x64.zip -Algorithm SHA256
   ```
4. Extract the entire ZIP. Open the Ginja folder and launch `Ginja.exe`.
   Keep the `_internal` folder alongside the executable.

No separate Python installation is needed for the compiled distribution.
The binary is unsigned; Windows SmartScreen may display a warning.
Only run a package from a trusted release after verifying the checksum.

See [installation and verification](docs/INSTALL.md).

## Technical overview

```mermaid
flowchart LR
    I["MIDI / Xbox input"] --> R["Rule matching"]
    R --> A["Ordered MIDI / OBS actions"]
    W["Windows & device APIs"] --> P["Polling / normalized state"]
    P --> D["Dashboard modules"]
    P --> O["Floating monitors"]
    P --> E["Events / diagnostics"]
```

- **Python / PyQt6:** GUI, modular windows, timers, state and event handling.
- **Mido / python-rtmidi:** MIDI input, output and message routing.
- **Windows APIs:** XInput, Windows.Gaming.Input, Core Audio, WLAN, Bluetooth and peripheral discovery.
- **sounddevice / psutil:** audio endpoint discovery and system/process telemetry.
- **OBS WebSocket:** configured OBS connection and supported actions.
- **Open-Meteo:** optional forecast for a selected city, not Windows Weather widget synchronization.
- **PyInstaller:** portable Windows executable and bundled runtime.

## Engineering behind this release

| Problem observed | Response |
|---|---|
| Duplicate windows after packaging | Isolate frozen audio discovery using a dedicated helper and temporary JSON response. |
| Sluggish dragging, resizing and stretched layouts | Reduce unnecessary relayout; preserve native window chrome and bound dashboard sizing. |
| Corrupted Unicode text | Restore a known-good backup; preserve UTF-8 and validate syntax. |
| Windows detected a controller but Ginja did not | Test the XInput API independently, then integrate state handling and feedback. |
| Audio controls unavailable | Integrate native Core Audio access with endpoint fallback and read-back. |

Read the [engineering case study](docs/ENGINEERING_CASE_STUDY.md) for symptoms,
diagnostic evidence and implementation decisions. No unmeasured speed or latency claims
are made.

### Build verification

The author's Windows PC compiled v2.0.0 using Python 3.12 and PyInstaller.
All five release-tool checks passed; the actual frozen audio-discovery probe
completed successfully. Original application artwork was imported, and the portable ZIP
and checksum were created. The author reported successful application launch and
general operation. Cross-machine portability and individual hardware acceptance tests
are documented separately; see [validation](docs/VALIDATION_v2.0.0.md).

## Build from source

Use Windows x64 and Python 3.12. From the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Ginja.ps1
```

For a different Python installation or graphics folder, use `-PythonExe` and
`-AssetSource`. If approved graphics are already in the repository, specify
`-AssetSource .\src\assets`. The script uses a separate build environment and
packages the EXE with its runtime. See [build instructions](docs/BUILD_AND_PUBLISH.md).

## Important limitations and privacy

- Battery, FPS, Wi-Fi and endpoint readings depend on supported hardware, drivers and
  permissions. Unavailable values are shown as unavailable.
- Controller routing starts in monitor-only mode; arming or testing a rule may send real
  actions to configured targets.
- Keyboard feedback is opt-in and session-only. Key labels may appear when typing in
  other applications; disable feedback before entering sensitive information.
- Ableton, OBS, MIDI and Discord integrations depend on the respective applications,
  configuration and available APIs. Weather requires a configured city and network access.
- The project is not affiliated with the third-party vendors represented by integrations.

## Product documentation and release history

### New in 2.0

- [2.0 release notes](docs/RELEASE_NOTES_v2.0.0.md)
- [Visual release brief](docs/GINJA_2.0_Release_Brief.pdf)
- [Windows build record](docs/WINDOWS_BUILD_RECORD.md)
- [Video showcase notes and chapters](docs/VIDEO_SHOWCASE.md)
- [Engineering case study](docs/ENGINEERING_CASE_STUDY.md)
- [Changelog](CHANGELOG.md) · [Current roadmap](docs/ROADMAP_v2.0.0.md)
- [Original Studio to Stage showcase](docs/media/v1_studio.webp)
- [MIDI routing and custom hardware](docs/media/v1_routing.webp)

### Original release: studio, hardware and code anatomy

- [Rig Integration And Software Rollout (PDF)](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/download/portfolio-docs-v1/Ginja_Rig_Integration_And_Software_Rollout.pdf)
- [Code Anatomy (PDF)](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/download/portfolio-docs-v1/Ginja_Code_Anatomy.pdf)
- [Illustrated user manual](docs/USER-MANUAL.md) · [46-page PDF](docs/Ginja_Visual_User_Manual.pdf)
- [Original product release handbook](docs/Ginja_Product_Release_Handbook.pdf)
- [Original case study](docs/CASE-STUDY.md) · [Architecture](docs/ARCHITECTURE.md)
- [Original roadmap](ROADMAP.md) · [Support](SUPPORT.md) · [Privacy](PRIVACY.md) · [Rights and attribution](RIGHTS.md)

Original guides describe the v1 interface and remain available as historical references;
use the 2.0 notes for the updated controls.

## Feedback

Use [GitHub Issues](https://github.com/rydos15/Ginja-Live-Rig-Monitor/issues) to
report a reproducible issue or suggest a workflow improvement. Include the Windows
version, feature, steps, expected and actual behavior, and redacted evidence.

## License

Application source: [GPL-3.0-only](LICENSE). Personal Ginja branding and artwork
are separately reserved. See [third-party notices](THIRD_PARTY_NOTICES.md) for
dependency licensing and artwork attribution.

**Independent development by Ryan Dostaler · AI-assisted implementation and hands-on validation.**
