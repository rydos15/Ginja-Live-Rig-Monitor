# Changelog

## 2.0.0 — Windows Control Center
### Added
- Basic/Advanced views, 10 independently selectable modules, Simple/Detailed module cards.
- Dockable/collapsible System Overview, Popout Console and Dashboard Modules.
- System, Studio and Activity popout groups; split system metrics; 50–225% sizing,
  values-only display, layout lock, top/bottom/left/right alignment, independent pin,
  saved workspace snapshots and recall. S/M/L main-window presets and Home.
- Xbox controller diagnostics with XInput and Windows.Gaming.Input fallback,
  button/bumpers/trigger/stick feedback, battery when reported and explicitly armed
  button-to-MIDI/OBS rules. Trigger route threshold with hysteresis.
- Bluetooth/peripheral discovery, compatible battery readings, opt-in temporary
  keyboard feedback, mouse movement and Windows pointer settings.
- Windows default endpoint volume and mute controls (system playback and capture),
  refresh, Sound settings shortcut, native WLAN link quality, negotiated link rates.
- Clock popout and seven-day Open-Meteo weather monitor; current-conditions shortcut.

### Changed
- Full modular dashboard and control hierarchy; removed legacy TFD and large
  Studio/Gamer graphics from main view. Date and clock in masthead.
- Mixer visible by default; Wi-Fi status in System Overview; weather icon next to clock.
- Batched/guarded UI refreshes, separated worker polling, bounded aspect/layout geometry.
- Missing telemetry explicitly shown as unavailable rather than fabricated measurements.
- Organized stable source tree, allowlisted asset importer, reproducible packaging
  workflow, build manifest, ZIP integrity and SHA-256 generation.

### Fixed / addressed
- Frozen audio discovery no longer recursively launches the full GUI; dedicated
  helper switch. Release packaging uses a per-probe JSON result file rather than
  depending on stdout from a windowed executable.
- UTF-8 text corruption introduced while editing source; source restored from backup,
  patch applied via explicit UTF-8 and syntax validated.
- Drag/resize lag and distorted wide Advanced layouts: reduced unnecessary layout
  recalculation and constrain scalable content; deferred relayout; consistent sizing.
- Xbox detection discrepancy despite Windows connection: added native diagnostics and
  fallback, then visually represented reported states; hardware availability varies.
- Mixer default endpoint wrapper/compatibility issues: native Core Audio role
  fallback, read-back, refresh and explicit unavailable states.
- Correct frozen startup registry command (EXE only, rather than EXE plus internal source path).

### Validation
Source checks and isolated/simulated scenarios passed. Native Windows x64 build,
all five release-tool tests, frozen audio probe, artifact ZIP and SHA-256 generation
completed on December 18, 2026. The author reports successful launch and general
operation. Clean-machine portability and individual hardware acceptance remain
separate checks; no benchmark-based speedup or universal compatibility is claimed.

## Original release
See the [original showcase](https://github.com/rydos15/Ginja-Live-Rig-Monitor/releases/tag/showcase-v1) and preserved Git history for v1.
