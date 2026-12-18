# Release validation checklist
Record the Windows version, architecture, source commit/tag, package hash, test date,
result and a sanitized screenshot or short note for any failure. Do not commit raw
logs or machine-specific settings.

## Evidence available at staging
- [x] All main/companion Python files compile.
- [x] Five automated release-tool tests: compile, allowlist import, missing art,
  isolated file-output audio probe without stdout, ZIP integrity and SHA-256.
- [x] Reorganized release source started offscreen using Qt5 compatibility adapter
  and simulated Windows peripherals. Validated ten modules, audio fixture, Xbox
  battery fixture, Wi-Fi placement, weather toggle and S/M/L centered-clock geometry.
- [x] Earlier V6 simulated UI tests included four edge alignments, lock/pin,
  save/recall, clock and forecast fixture, key opt-in, audio request/read-back.
- [x] Historical physical XInput probe captured changing stick readings on user's PC.
- [x] User confirmed corrected text and substantially smoother behavior during
  earlier iterations. No measured speed benchmark.
- [x] Native Windows x64 PE build on December 18, 2026: Python 3.12.10 / PyInstaller 6.22.3; pip check and all five tests passed; frozen audio probe completed; original artwork imported; ZIP and SHA-256 generated.
- [x] Author reported successful launch and general operation of the executable, including after moving the folder to Desktop. This is a general acceptance report, not individual evidence for every row below.
- [ ] Clean-machine launch and all real device/driver tests below.

## Windows acceptance (before stable release)
| Check | Expected |
|---|---|
| Build command & frozen probe | EXE exists; actual child writes device/host schema; ZIP test/hash succeeds. |
| Clean Windows x64 (Python not installed) | Extract whole ZIP; standalone EXE launches, remains stable through multiple 5-second audio polls; no duplicate windows. |
| Startup / close | Main GUI opens; tray behavior follows settings; quit closes monitors and workers. Test opt-in startup separately; disable it after test. |
| Text | No mojibake; date, title, arrows, buttons and labels legible. |
| Graphics | All original logos, cards, images and tutorial steps appear. |
| Dashboard | Basic/Advanced switch; S/M/L, Home, all sections dock/pop/collapse; advanced view remains bounded when maximized. |
| Popouts | All three groups; individual close; split/merge; lock/pin; values-only; 50, 75, 100, 125, 150, 175, 200, 225%; smooth dragging/resizing; each direction packs sensibly; Save/Recall. |
| Mixer | Default system + mic sliders/mutes match Windows Sound; reverse changes from Windows read back; output/input swap or unplug then Refresh; unsupported endpoints show unavailable. |
| MIDI | Actual device CC value reaches monitor; configured routing sequence reaches intended test destination. Do not use live production settings. |
| OBS | Connection, recording state, scene change using disposable test scene; disconnect/reconnect; no stored password in repo. |
| Xbox | Controller USB/Bluetooth or supported adapter; live A/B/X/Y/LB/RB/LT/RT, sticks, connect/disconnect; battery when provided; unarmed press cannot route; arm and verify one press sends intended test action; disarm on disconnect. |
| Keyboard/mouse | Feedback off at startup; enable test key with no secrets typed; label clears; disable and close last feedback panel; mouse speed is screen movement/Windows setting, not hardware DPI. |
| Bluetooth | Connected device list and supported battery; no values fabricated; unplug/disconnect. |
| Wi-Fi | Link quality when Windows allows; disconnected or permission-limited status clear; settings opens. |
| Weather and clock | Choose a city, realistic current condition and 7-day forecast; click shortcut toggles popout, right-click settings; offline stale/unavailable status; clock time updates and popout resizes. |
| Long run | 30-minute session under realistic load: observe dragging, resizing, polling, memory/CPU, error log, shutdown. Record measured values if comparing. |
| Privacy/security | Scan repo, release archive, graphics; no personal logs, raw input, credentials or identifying device paths; review third-party terms and corresponding sources. |
| Delivery | Download actual GitHub draft-release asset; verify exact SHA-256; run it; stable tag only after acceptance. |
