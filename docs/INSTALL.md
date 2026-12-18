# Install Ginja 2.0 (Windows x64)
The completed distribution is a ZIP containing a `Ginja` directory, `Ginja.exe`,
its internal runtime, notices and build metadata. It is portable, not an installer.

1. Download the candidate ZIP and matching SHA-256 file from a trusted GitHub release.
2. Verify in PowerShell: `Get-FileHash .\Ginja-2.0.0-Windows-x64.zip -Algorithm SHA256`.
   Compare the complete hash to the published value.
3. Extract the **whole** directory. Do not move Ginja.exe away from `_internal`.
4. Launch Ginja.exe. No administrator privileges should be required. An unsigned
   build may trigger Windows SmartScreen; don't bypass warnings for unknown or
   mismatched downloads. Only run your verified build if you trust its origin.
5. Start with Basic View, then Advanced View to choose modules. Open Popout Console
   to set scale, group launchers, alignment and pinning. Use Suite for diagnostics.
6. Select a city in Suite → Weather (or right-click the weather shortcut);
   the location is saved locally and a forecast is requested only after configuration.
7. Quit from the application or tray. To remove the portable app, delete its extracted
   directory; local per-user settings and session data are separate from the ZIP.

Hardware support varies. MIDI and audio devices require their normal Windows drivers;
OBS WebSocket must be enabled and configured for supported OBS commands. Do not enable
controller routing or use Test Sequence until the target devices and actions are correct.
