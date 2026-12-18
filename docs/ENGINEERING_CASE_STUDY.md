# Ginja 2.0 | Engineering case study
## From a studio monitor to a modular control center

**Project owner:** Ryan Dostaler  
**Role:** Product requirements, hardware integration, hands-on Windows troubleshooting,
iterative UI acceptance, and AI-assisted Python development.

### Problem and objective
I built Ginja for a rig where several independent layers have to work together:
MIDI, audio interfaces, DAW, OBS, GPU/CPU and Windows peripherals. The first release
demonstrated visibility and routing. When I migrated to a new Windows PC and began
packaging it for distribution, I found that feature completion was only part of
product delivery. The application needed to be portable, predictable and easy to
customize, with diagnostic feedback where Windows did and did not expose data.

### Troubleshooting record

| Observed on Windows | Investigation / decision | Implemented response | Evidence and remaining check |
|---|---|---|---|
| Extra Ginja window repeatedly appeared after freezing | Audio discovery launched the current interpreter every five seconds. In frozen mode, sys.executable is Ginja.exe, not python.exe. The Python -c call was starting the app instead of an isolated query. | Dedicated --audio-discovery switch; package-specific --audio-discovery-file response path; preserve timeout and cleanup. | User confirmed source probe emitted JSON device/host lists and initial launch stabilized. Frozen file-output branch passed a no-stdout fixture test; the final Windows packaging log confirms the actual frozen helper ran successfully. Check sustained polling during normal use. |
| Unexpected indent at line 799; weird characters (e.g. broken em dash) | PowerShell output showed IndentationError; compared Ginja.py against .bak with explicit UTF-8. Backup contained the correct title; edited file contained mojibake. | Correct indentation and restore known-good UTF-8 source, reapply limited fix with Python read/write encoding and compile before writing. | py_compile succeeded. The user confirmed text issue fixed; later search for common mojibake returned no matches. Recheck title, icons, labels in final EXE. |
| Main and floating windows dragged sluggishly; popouts jumped after release; full-width Advanced View distortion | Reproduced through actual screenshots and interactive feedback; a proposed clock-refresh patch did not match the real source, so we checked the function rather than forcing a blind replacement. | Guard UI updates, defer/coalesce relayout, bound logical dashboard surface, use separate floating sections, scale controls and direction-aware placement. Preserve Windows-native title bar after a custom-chrome build failed to open. | User reported smoother interaction and safe build opened; simulated UI/layout checks passed. Compare movement, resizing and CPU under workload on Windows; no quantified improvement measured. |
| Windows showed Xbox connected but Ginja did not | Ran a standalone diagnostic against XInput. User output showed xinput1_4.dll, slot 1 with live changing thumbstick readings, and other slots returning 1167. This localized the issue to app-side discovery/representation versus a missing device. | Native XInput state and fallback Windows.Gaming.Input; normalize backend states, show physical buttons/trigger pressure, expose diagnostics, and add optional button CC triggers with explicit arming and edge handling. | Physical probe output demonstrated actual input on user's PC; simulated application readings and routing state were exercised. Final integrated controller connect/disconnect, battery and MIDI/OBS routing require live verification. |
| Controller, keyboard and mouse battery values were absent | XInput battery and Windows device/provider capabilities vary; Bluetooth radio detection does not prove a specific transport. | Read supported Windows/PnP/BLE cached battery values; associate only unambiguous device matches; show unavailable if unsupported. | Synthetic device readings used to verify UI and missing-value paths. Actual values depend on drivers and devices. |
| System slider did not move; mic showed unavailable | Endpoint wrappers and default-device role selection differed across library versions. No guaranteed capture endpoint. | Replace wrapper path with direct Windows Core Audio COM calls using default-role fallback, get/set volume and mute, read-back and detail tooltips; Refresh/Sound shortcuts. | Native COM call dispatch was tested with fixtures; no claim of a solved physical mic until the user's actual endpoint responds. |
| Features existed but were hard to locate | User iteratively reviewed the hierarchy: controls shifted, popout scaling was unclear, dashboard popout behavior referred back to main view. | Stable navigation, modular sections, Simple/Detailed views, popout-local content, grouped launchers, Save/Recall, directional alignment, independent Pin, and top-row condition/time display. | Offscreen render review and simulated control tests passed. User reported good progress; final acceptance covers each control at S/M/L and 50–225%. |

### Architecture and separation of concerns
- **Input and orchestration:** Mido/rtmidi receives MIDI data. XInput/WGI normalizes
  controller state. Rule engine matches source, CC, channel and value or eligible
  controller-button edges, then routes ordered actions with configured delays.
- **Windows telemetry:** ctypes COM endpoint reads and writes, native WLAN link
  quality, audio discovery child, peripheral discovery and gamepad polling.
- **Presentation:** PyQt event loop, dashboard module selection, scaled/floating
  sections and synchronized popout state. Worker threads isolate potentially slow
  hardware/network jobs; QTimer schedules reads and UI updates.
- **Diagnostics:** Local event and session reports, explicit unavailability, read-back
  and tooltips. Avoid exposing private content in public screenshots.
- **Delivery engineering:** Native Windows onedir bundle, allowlisted artwork,
  dependency manifest, checksums, clean-machine acceptance and rollback.

### What this demonstrates in an interview
The strongest story is not simply adding features. An actual hardware and packaging
migration exposed failure modes that were invisible in development. I compared
evidence with expected behavior, isolated subsystems, avoided speculative patches,
worked from a known-good baseline, used AI-assisted implementation, and iteratively
accepted changes against a real product workflow.

### Delivery milestone — December 18, 2026

Following the incremental development and troubleshooting cycle, I built the
application on my Windows PC. The build recorded Python 3.12.10 and PyInstaller
6.22.3, found no broken package requirements and passed all five release-tool
tests. It imported the original artwork and generated the executable, complete
runtime directory, portable ZIP and SHA-256 file. The isolated frozen audio
discovery check completed. I launched the portable executable and confirmed
general operation, including after moving its containing directory to Desktop.

The final release record should distinguish this confirmed development-PC
build/launch from independent clean-machine testing and individual peripheral
checks. It is not a claim of universal compatibility or benchmarked speed gains.

### Quality and next steps
This is a portfolio release, not a claim of production-grade universal compatibility.
Document the remaining tests, preserve a stable version, collect public feedback
and make later improvements through small, testable releases. Do not invent timing
benchmarks, hardware coverage, measured latency or signed distribution status.
