# CLAUDE.md – BandControl

Projektgedächtnis. Lies es, bevor du am Code arbeitest. Sprache für UI, Logs und Doku: **Deutsch** (Sebi ist Österreicher). Code-Bezeichner bleiben englisch.

## Ziel

Sebi (Sebastian, GitHub `MGSebi`) will seinen **Windows-PC mit dem Meta Neural Band steuern**, ohne die Ray-Ban-Display-Brille. Gewünscht:
1. Maus-Cursor (Unterarm bewegt den Zeiger, Pinch = Klick)
2. Shortcuts, virtuelle Desktops und eigene Befehle
3. Präsentationen (Folien weiter/zurück)

Vorgabe: „so einfach wie möglich“. Dazu gehören eine schöne, dunkle Oberfläche („Liquid Glass“), ein Installer und Ein-Klick-Updates.

## Stand (2026-12-29)

- **Version 0.3.1**, Repo **https://github.com/MGSebi/BandControl-** (öffentlich), Releases `v0.2.1`, `v0.3.0`, `v0.3.1`. **58 Tests grün**, pyflakes sauber.
- Auf Sebis Desktop-PC funktioniert:
  - Stick TP-Link UB500 (`2357:0604`) mit WinUSB; „Bluetooth-Stick geöffnet (usb:1)“
  - Meta-Anmeldung im eigenen Fenster (`meta_session.bin` vorhanden)
- **Offener Fehler Nr. 1:** Seit 2026-12-17 sucht BandControl in Schleife „Band im Kopplungsmodus“ (über 8000-mal) und findet das Band nie. Es wurde also noch **nie ein echtes Band gekoppelt**.
  - Zu prüfen: Sendet das Band im Kopplungsmodus überhaupt Advertising? Unter welchem Namen bzw. mit welchen Dienst-UUIDs?
  - Siehe `BandLink`-Scan in `transport.py` (Filter: Name „Meta Band …“ bzw. bekannte Adresse). Zuerst mit `-v` (Debug-Exe) alle gesehenen Advertisements loggen und den Filter mit Kinesis vergleichen (`Sources/Kinesis/*` im Kinesis-Repo).
- Sebis Desktop: Das eingebaute Bluetooth (`0489:E0E2`) meldet einen Fehler. Der UB500 war Windows' einziges Bluetooth, mit WinUSB hat Windows dort jetzt kein Bluetooth mehr.

## Entwicklung auf einem neuen Rechner (z. B. Sebis Laptop)

```powershell
winget install Git.Git Python.Python.3.14 GitHub.cli JRSoftware.InnoSetup   # Inno nur zum Installer-Bauen
git clone https://github.com/MGSebi/BandControl-.git BandControl
cd BandControl
dev_setup.bat                 # .venv + alle Pakete + Tests
.venv\Scripts\python BandControl.pyw -v    # aus dem Quellcode starten (ausführliches Log)
```
- Git-Autor nur repo-lokal: `git config user.name MGSebi`, `git config user.email 140626205+MGSebi@users.noreply.github.com` (anonyme Adresse, nicht die echte Mail).
- `gh auth login --web --git-protocol https` (gh liegt unter `C:\Program Files\GitHub CLI\gh.exe`, im PATH der Claude-Shell oft nicht).
- Laufzeitdaten sind **pro Rechner**: `%APPDATA%\BandControl`. `identity.bin` und `meta_session.bin` sind DPAPI-verschlüsselt und lassen sich nicht kopieren. Auf jedem Rechner neu bei Meta anmelden.
- **Das Band hat nur einen Besitzer.** Wird es auf dem Laptop gekoppelt, gehört es dem Laptop, und der Desktop muss neu koppeln.
- Der WinUSB-Treiber (Zadig) gilt **pro Rechner**: Am Laptop den Stick erneut mit Zadig umstellen (Options → List All Devices → „TP-Link Bluetooth USB Adapter“ 2357 0604 → WinUSB). Vorher klären, ob der Laptop eigenes Bluetooth hat, sonst ist danach Windows-Bluetooth weg.

## Bauen und veröffentlichen

1. Version in `bandcontrol/__init__.py` erhöhen.
2. `build.bat`. Das macht: Tests, Realtek-Firmware nach `build/firmware`, Icon, PyInstaller (`packaging/BandControl.spec`, 2 Exes), Inno Setup (`packaging/installer.iss`). Ergebnis: `dist\BandControl-Setup-<v>.exe` + `.sha256`.
3. Committen und pushen, dann `gh release create v<v> dist\BandControl-Setup-<v>.exe dist\BandControl-Setup-<v>.exe.sha256 -R MGSebi/BandControl- --title "BandControl <v>" --notes "..."` (oder `packaging/release.ps1`).
4. Installierte Versionen finden das Update ca. 6 s nach dem Start. `releases/latest` zeigt direkt nach dem Release bis ~20 s noch die alte Version (Cache).

Commit-Abschluss: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`

## Architektur (nicht ändern ohne Grund)

- Es gibt **keine offizielle Schnittstelle**. Das Band-Protokoll ist ein **Port von Kinesis** (github.com/callbacked/kinesis, MIT, macOS/Swift, Commit `5c78485f` ausgewertet).
- Das Band nutzt **BLE L2CAP CoC (PSM 255)**. Windows hat dafür keine API. Deshalb steuert **Bumble** (Googles Python-BT-Stack) einen eigenen USB-Stick über **WinUSB**.
- Verworfen: Raspberry Pi als Brücke, ESP32-Dongle.

```
BandControl.pyw         Einstieg; leitet fehlendes stdout/stderr auf devnull (sonst hängt pywebview in der Exe)
                        Befehle: run | callback <url> | login <url> | forget | usb | firmware [dir]; -v; --minimized
bandcontrol/
  app.py                App: Fenster im Hauptthread, Tray- und Bluetooth-Thread, Verbindungs-Manager,
                        Autostart (HKCU Run), Single-Instance-Mutex + show.flag, Logging (inkl. excepthooks)
  webview_app.py        Hauptfenster = Web-UI in WebView2 (pywebview). Klasse Api: von JS aufrufbar
                        (Attribute mit _, sonst exponiert pywebview sie). Pusher-Thread → window.bc.push(state)
  webui/                index.html, app.css (Liquid Glass), app.js (alle Seiten, Dialoge), band.png/.json
  gui/                  alte CustomTkinter-Oberfläche, nur Rückfall ohne WebView2
  login_window.py       Meta-Anmeldung als eigener Prozess, fängt fb-viewapp://frl_login in NavigationStarting ab
  meta.py               Meta-Login-Ablauf (Fenster, Browser als Rückfall) und PairClient (Ownership-HTTP)
  transport.py          BandLink: Scan → Connect → SMP → GATT-PSM → L2CAP CoC → Session
  controller.py         Gesten → Aktionen, Profile, Dial (volume/scroll/zoom), Maus-Modus
  commands.py           eigene Befehle (keys/text/run/url/shell/wait/click), eigener Thread pro Befehl
  actions.py            SendInput (Tasten, Unicode-Text, Maus); RecordingActions für Tests
  config.py             DEFAULTS, Aktionskatalog, Validierung, effective_binding (== Controller._binding)
  updater.py            GitHub-Release prüfen, Setup laden, SHA-256 prüfen, still starten; DEFAULT_REPO
  storage.py            DPAPI: identity.bin, meta_session.bin
  firmware.py           Realtek-Firmware von kernel.org; use_bundled() setzt BUMBLE_RTK_FIRMWARE_DIR
  protocol/             Kinesis-Port (wire, airshield, keys, session, ceremony, gestures, pointer)
tools/render_band.py    eigenes 3D-Modell des Bandes (numpy-Raymarcher, ~3 min) → webui/band.png
packaging/              BandControl.spec, installer.iss, build.ps1, release.ps1
tests/                  fake_band.py, E2E über Bumbles virtuelles Funknetz, Controller, Features, Login, Web-UI
```

## Protokoll (Kurzfassung, Details in Kinesis docs/protocol.md + docs/enrollment.md)

- GATT-Dienst `FEB8`, Characteristic `2D41DA7C-82B6-42AA-B34E-E2E01DF8CC1A` → PSM 255 (`ff00`, LE). Das Lesen braucht SMP-Verschlüsselung. Akku über `180F`/`2A19`.
- Framing: `u16 BE Länge | u16 BE Kanal | u32-Wörter (Bit 31 = weiteres Wort) | protobuf`.
- Handshake: RequestEncryption `0x02000001` auf `0x8001`. Das Band antwortet mit Parameter 3 + EnableEncryption `0x02000002`.
- AirShield: AES-256-CBC (verketteter IV), HMAC-SHA256/8 über LE-Zähler + Body, Padding `0xC0+n`. Schlüssel: `K=HKDF(SHA256(ECDH), salt=SHA256(H‖challenge‖seed), info="AirShield")`.
- Owner-Trust: EnableTrust `[0x81000024, 0x02001000]` auf `0x8002`. Antwort `0x03001000` = ok, `0x03001043` = fremder Schlüssel. Danach EndLinkSetup, DeviceInfo `0x8003`, Stream-Abo `0x8005` (3 = Gesten, 6 = Gyro, 8 = Quaternion).
- Erst-Kopplung: Identity Read `0x02003000` → SkipChallenge `0x02002000` → StartChangeOwner `0x02002002` → FinishChangeOwner `0x02002004` → `0x02002005`. Dazwischen `graph.facebook-hardware.com/pair_request` und `/pair`.
- Meta-Login: `webview_tokens_query` → auth.meta.com (eigenes Fenster) → `fb-viewapp://frl_login?token&blob` → `webview_blobs_decrypt` → `ar-genai.graph.meta.com/login`.

## Entscheidungen und Fallstricke

- **Tests senden nie echte Eingaben:** `App(actions=RecordingActions())`, Datenordner per `BANDCONTROL_HOME`.
- **Firmware:** kernel.org liefert automatischen Downloads seit Ende 2026 HTTP 403. `firmware.py` lädt zuerst vom offiziellen GitLab-Spiegel (`gitlab.com/kernel-firmware/linux-firmware`).
- **Beim Testen nie `taskkill /IM BandControl.exe`.** Das beendet auch Sebis laufende App. Immer per PID beenden.
- **pywebview-Fensterattribute (z. B. `on_top`) nicht aus Events ändern.** Das brachte WebView2 hart zum Absturz, beim Cookie-Banner von Meta (behoben in 0.3.1). Nach vorne holen nur per Win32 (`login_window.bring_to_front`).
- Brave (Sebis Standardbrowser) verwirft `fb-viewapp://` still. Deshalb gibt es das eigene Anmeldefenster.
- Ein zweiter Start bringt das Fenster nach vorne: Der zweite Prozess ruft `AllowSetForegroundWindow(-1)` und schreibt `show.flag`.
- Screenshots zum Testen **nur vom eigenen Fenster** (topmost + DWM-Rahmen, Prüfung per WindowFromPoint). `PrintWindow` liefert bei WebView2 Müll. Nie den ganzen Bildschirm aufnehmen.
- **Keine Meta-Produktfotos** (Urheberrecht, öffentliches Repo). Das Band-Bild ist ein eigenes 3D-Modell, eigenes Foto optional (`%APPDATA%\BandControl\band_photo.jpg`).
- Updater: verweigert Installation ohne Prüfsumme; installiert nur in der Exe (`sys.frozen`). 404 = Repo privat oder ohne Release (wird als Fehler gemeldet).
- Installer: pro Benutzer (`%LOCALAPPDATA%\Programs\BandControl`, kein Admin), wartet still auf `BandControlRunningMutex`, löscht `_internal` vor jedem Update.
- SMP `identity_address_type=RANDOM` und `refresh_resolving_list()` sind nötig, damit der Bond hält (im E2E-Test gefunden).
- Band-Suche: erst bekannte Adresse/RPA. Ein reiner Namenstreffer „Meta Band …“ zählt erst nach 6 s, wenn schon eine Adresse bekannt ist.
- Maus-Modus: Mittelfinger = Rechtsklick erst beim Loslassen, damit „Mittelfinger halten“ den Modus beenden kann.
- Bei Protokolländerungen zuerst `tests/fake_band.py` und `test_protocol.py` anpassen. Die Krypto-Testvektoren aus Kinesis bleiben unverändert.
- Lizenz: Der Kinesis-MIT-Hinweis in `LICENSE.txt` muss erhalten bleiben.

## Unverifiziert (am echten Band prüfen)

1. Advertising und Name des Bandes im Kopplungsmodus (siehe offener Fehler Nr. 1)
2. LE-CoC-Credits/MTU (`mtu=2048, mps=1024, max_credits=64`)
3. Restlicher Meta-Login nach „Fortfahren“ (Rückgabe abfangen ist nur mit einer Testseite geprüft)
4. `buttonHold` beim Mittelfinger, Cursor-Achsen bei echter Hand, Reconnect ohne Kopplungsmodus
