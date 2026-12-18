# -*- mode: python ; coding: utf-8 -*-
"""Windows x64, one-directory build. Do not use this spec on Linux."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_dynamic_libs, collect_data_files
from importlib.util import find_spec

root = Path(SPECPATH).resolve()
src = root / 'src'
# Only approved runtime images, not public media, user data or previous builds.
datas = [(str(src / 'assets'), 'assets')]
hidden = ['mido.backends.rtmidi', 'rtmidi', 'rtmidi._rtmidi', '_sounddevice']
binaries = []
# PortAudio payload (distribution layout varies by sounddevice version).
if find_spec('_sounddevice_data') is not None:
    datas += collect_data_files('_sounddevice_data')
    binaries += collect_dynamic_libs('_sounddevice_data')
if find_spec('winrt') is not None:
    hidden += collect_submodules('winrt', on_error='warn once')
    binaries += collect_dynamic_libs('winrt')
a = Analysis(
    [str(src / 'Ginja.py')], pathex=[str(src)], binaries=binaries, datas=datas,
    hiddenimports=hidden, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['PyQt5','PySide2','PySide6','tkinter'], noarchive=False,
)
pyz = PYZ(a.pure)
icon = root / 'build' / 'Ginja.ico'
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Ginja',
          debug=False, bootloader_ignore_signals=False, strip=False,
          upx=False, console=False, icon=str(icon) if icon.exists() else None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Ginja')
