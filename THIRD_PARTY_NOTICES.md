# Licenses, third-party components and attribution

**Ginja application code** — copyright 2026 Ryan Dostaler; GPL-3.0-only.
See LICENSE. The application's personal identity, brand artwork, studio photos,
promotional materials and tutorial artwork are separately reserved; the code license
does not grant trademark or personal image rights. Third-party service and device
marks remain the property of their respective owners; no affiliation is implied.

The requirements list runtime dependencies and the Windows build produces
BUILD_INFO.json plus collected license files from installed package metadata.

| Component | Purpose | Upstream |
|---|---|---|
| PyQt6 / Qt | UI and event loop | https://www.riverbankcomputing.com/software/pyqt/ and https://www.qt.io/ |
| Mido / python-rtmidi | MIDI I/O | https://mido.readthedocs.io/ and https://github.com/SpotlightKid/python-rtmidi |
| sounddevice / PortAudio | Audio device discovery | https://python-sounddevice.readthedocs.io/ and https://www.portaudio.com/ |
| psutil | Hardware/process telemetry | https://github.com/giampaolo/psutil |
| obsws-python | OBS WebSocket | https://github.com/aatikturk/obsws-python |
| pypresence | Optional Discord IPC | https://github.com/qwertyquerty/pypresence |
| Python/WinRT packages | Windows Gaming/Input and Bluetooth | https://github.com/pywinrt/pywinrt |
| Python / PyInstaller | Runtime and packaging | https://www.python.org/ and https://pyinstaller.org/ |
| Pillow | Build-time icon conversion | https://python-pillow.org/ |
| Open-Meteo | Weather data and geocoding | https://open-meteo.com/ |

Weather attribution is displayed in the forecast. Review the provider's applicable
terms for the intended usage; the current public API is intended for noncommercial
use in this portfolio project. PresentMon and external hardware management
applications are optional user-supplied tools, not included binaries.

## Before distributing binaries

Review the actual versions' license requirements rather than treating this list
as a legal determination. Include the correct notices and satisfy corresponding
source and redistribution obligations for shipped dependencies, in particular
GPL-distributed PyQt6/Qt, including source/build materials as required. The build
collects notices from installed distribution metadata but does not automatically
fetch all third-party corresponding sources or certify compliance. Review third-party
icons and hardware illustrations separately; only distribute them if authorized.
If necessary, replace with original or permitted artwork. The Ginja owner has chosen
GPLv3 for application code and retains separate personal artwork rights.
