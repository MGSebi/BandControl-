# BandControl

Steuert einen Windows-PC mit dem Meta Neural Band: virtuelle Desktops, Präsentationen, Lautstärke, eigene Befehle per Geste und eine Unterarm-Maus. Dunkle Oberfläche mit Einrichtungs-Assistent, Belegungs-Editor und Befehls-Editor, Installer und eingebautem Updater.

**Anleitung: [ANLEITUNG.md](ANLEITUNG.md)**

Kurz: USB-Bluetooth-Stick (Realtek RTL8761B, z. B. TP-Link UB500) → `BandControl-Setup-<Version>.exe` → in der App: Stick mit Zadig auf WinUSB, mit Meta anmelden, Band koppeln.

Aufbau:
- `bandcontrol/protocol/` – Band-Protokoll (Verschlüsselung, Handshake, Besitz-Zeremonie, Gesten, Maus-Filter), portiert aus [Kinesis](https://github.com/callbacked/kinesis)
- `bandcontrol/transport.py` – Bluetooth mit [Bumble](https://github.com/google/bumble) (L2CAP-CoC, das Windows selbst nicht anbietet)
- `bandcontrol/controller.py` – Gesten → Aktionen, Profile, Dial, Maus-Modus
- `bandcontrol/commands.py` – eigene Befehle (Tasten, Text, Programme, Webseiten, Konsole, Warten, Klicks)
- `bandcontrol/actions.py` – Tastatur/Maus/Text über Windows `SendInput`
- `bandcontrol/gui/` – Oberfläche (CustomTkinter), Band-Grafik und Icons (Pillow)
- `bandcontrol/updater.py` – Updates aus GitHub-Releases (SHA-256-geprüft, stiller Neuinstall)
- `bandcontrol/meta.py` – Meta-Anmeldung und Kopplungs-Belege
- `packaging/` – PyInstaller-Spec, Inno-Setup-Skript, `build.ps1`, `release.ps1`
- `tests/` – u. a. Kinesis-Krypto-Testvektoren und ein Ende-zu-Ende-Test über Bumbles virtuelles Funknetz mit simuliertem Band

Entwickeln: `install.bat`, Tests mit `.venv\Scripts\python -m pytest -q tests`, Installer mit `build.bat`.
