# GINJA 2.0.0 — Windows Control Center
**Your workflow. In view.**

From the first Studio to Stage release, Ginja was built around one idea: make
the status of a connected rig visible without disrupting the work. This update
extends that idea beyond MIDI and studio tools into a modular Windows command
center, giving users more control over what is visible and where it appears.

## A workspace that adapts to the user
Start with Basic View, then select the ten dashboard modules you actually need
in Advanced View. Collapse sections, choose compact or detailed cards, or move
individual sections into dedicated windows. The redesigned Popout Console groups
System, Studio and Activity monitors. Split system readings, scale monitors from
50 to 225 percent, show values only, pin, lock, align to any display edge and save
or recall your workspace.

## Roadmap item delivered: controller integration
The original Studio to Stage video previewed Xbox support. Ginja 2.0 introduces
live controller diagnostics using XInput and Windows.Gaming.Input fallback:
face buttons, bumpers, triggers and sticks; battery information when exposed by
the device/API; and optional saved button-to-MIDI/OBS rules. Routing starts in
monitor-only mode and requires explicit arming.

## More context for troubleshooting
- Bluetooth and connected peripherals: battery where available, device connection
  information, opt-in live physical-key labels and mouse feedback.
- Windows system mixer: default playback and capture volume, mute, refresh and
  direct access to Windows Sound settings.
- Wi-Fi link quality and negotiated link speeds, where Windows exposes them.
- Windows-sized dashboard presets, clock, and optional seven-day weather popout
  using Open-Meteo and your selected city.

## Engineering improvements
The update also addresses real issues discovered during migration and testing:
duplicate-window launching during frozen audio discovery, corrupted characters
after a source edit, sluggish dragging and resizing, Advanced View stretching,
controller detection discrepancies and unavailable mixer endpoints. See the
[engineering case study](ENGINEERING_CASE_STUDY.md) for the symptom, diagnostic
work, design decision and verification method.

## Compatibility and release verification
Windows 10/11 x64 target. Hardware readings depend on drivers, device interfaces,
software availability and permissions; not all controllers or Bluetooth batteries
are exposed by Windows. Weather is not direct Windows Weather synchronization.
Keyboard feedback is session-only and off by default; no key history is saved.
Controller routing is monitor-only until armed.

The public release ZIP should contain Ginja.exe and its required runtime directory.
Verify the published SHA-256 before opening. Unsigned builds may prompt SmartScreen.
Retain the existing legacy release for rollback.

## Showcase and downloads

The [90-second product update](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/v2.0.0)
follows the original Studio to Stage release style and includes application-rendered
examples with simulated readings. See the [README](https://github.com/rydos15/Ginja-Live-Rig-Monitor)
for the original showcase, Code Anatomy document, documentation and updated case study.

## Build and validation record

Native Windows x64 build completed December 18, 2026. All five release-tool tests
passed; the frozen audio-discovery helper completed; original graphics were
imported; the portable ZIP and SHA-256 checksum were generated. The author
confirmed successful launch and general operation. See the validation checklist for
remaining cross-machine and device-specific checks. The release video and product
graphics should use approved footage and clearly identify illustrative readings.

### Release assets

- `Ginja-2.0.0-Windows-x64.zip` — portable executable and runtime
- `Ginja-2.0.0-Windows-x64.zip.sha256` — integrity checksum
- Source and build tooling — application GPLv3; branding separately reserved
