# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build: two programs in one folder, sharing all libraries.
#   BandControl.exe        - window + tray, no console
#   BandControl-Debug.exe  - the same with a console and detailed log (for troubleshooting)
# Run through packaging/build.ps1 (it prepares build/firmware and build/BandControl.ico first).

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from bandcontrol import __version__  # noqa: E402

numbers = tuple(int(n) for n in __version__.split(".")[:3]) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("040704B0", [
        StringStruct("CompanyName", "BandControl"),
        StringStruct("FileDescription", "BandControl - Meta Neural Band für Windows"),
        StringStruct("FileVersion", __version__),
        StringStruct("ProductName", "BandControl"),
        StringStruct("ProductVersion", __version__),
        StringStruct("LegalCopyright", "MIT (Kinesis-Protokoll), Apache 2.0 (Bumble)"),
    ])]), VarFileInfo([VarStruct("Translation", [0x0407, 1200])])],
)

datas = collect_data_files("customtkinter") + collect_data_files("libusb_package")
datas.append((str(ROOT / "LICENSE.txt"), "."))
datas.append((str(ROOT / "bandcontrol" / "webui"), "bandcontrol/webui"))  # the window: HTML, CSS, JS, band model
firmware = ROOT / "build" / "firmware"
if firmware.is_dir() and any(firmware.iterdir()):
    datas.append((str(firmware), "firmware"))
else:
    print("WARNUNG: build/firmware fehlt - Realtek-Firmware wird nicht mitgeliefert")

binaries = collect_dynamic_libs("libusb_package")
hidden = ["webview.platforms.edgechromium", "webview.platforms.winforms", "clr", "bumble.transport.usb", "bumble.transport.pyusb", "bumble.drivers.rtk", "bumble.drivers.intel",
          "bumble.apps.usb_probe", "pystray._win32", "PIL._tkinter_finder"]
icon = str(ROOT / "build" / "BandControl.ico")

a = Analysis(
    [str(ROOT / "BandControl.pyw")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["pytest", "_pytest", "grpc", "bumble.transport.android_emulator", "bumble.transport.android_netsim",
              "numpy", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

app = EXE(pyz, a.scripts, [], exclude_binaries=True, name="BandControl", console=False, icon=icon,
          version=version_info, upx=False)
debug = EXE(pyz, a.scripts, [], exclude_binaries=True, name="BandControl-Debug", console=True, icon=icon,
            version=version_info, upx=False)
coll = COLLECT(app, debug, a.binaries, a.datas, name="BandControl", upx=False)
