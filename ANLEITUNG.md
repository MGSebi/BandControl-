# BandControl – Meta Neural Band als PC-Steuerung (Windows)

Mit BandControl steuerst du deinen Windows-PC mit dem Meta Neural Band: virtuelle Desktops wechseln, Präsentationen weiterschalten, Lautstärke per Pinch-und-Drehen, eigene Befehle per Geste und eine Maus, die du mit dem Unterarm bewegst.

> **Status: experimentell.** Das Band hat keine offizielle PC-Schnittstelle. BandControl nutzt das Bluetooth-Protokoll, das das Open-Source-Projekt [Kinesis](https://github.com/callbacked/kinesis) nachgebaut hat (dort läuft es auf dem Mac mit echten Bändern). Die Windows-Version ist gegen ein simuliertes Band getestet, **noch nicht gegen ein echtes**. Ein Firmware-Update von Meta kann es jederzeit kaputt machen.

---

## Was du brauchst

1. **Einen USB-Bluetooth-Stick mit Realtek-Chip (RTL8761B)**, zum Beispiel **TP-Link UB500** oder **ASUS USB-BT500** (ca. 10–15 €).
   *Warum?* Das Band schickt seine Daten über einen speziellen Bluetooth-Kanal (L2CAP CoC), den Windows für Programme nicht freigibt. BandControl übernimmt deshalb einen eigenen Stick direkt. Das eingebaute Bluetooth deines PCs bleibt davon unberührt (Kopfhörer usw. funktionieren weiter).
2. **Ein Meta-Konto** (einmalig zum Koppeln).

Python brauchst du **nicht** – der Installer bringt alles mit (auch die Firmware für den Stick).

## Installation

1. **`BandControl-Setup-<Version>.exe`** doppelklicken. Installiert wird nur für dein Benutzerkonto, ohne Admin-Rechte. Auf Wunsch mit Desktop-Verknüpfung und Autostart.
   *Hinweis:* Weil der Installer nicht digital signiert ist, zeigt Windows SmartScreen eventuell „Der Computer wurde durch Windows geschützt“ → **Weitere Informationen → Trotzdem ausführen**.
2. BandControl startet und öffnet die Seite **Einrichtung**. Die drei Schritte dort:

### Schritt 1 – Stick auf WinUSB umstellen (einmalig)

1. Stick einstecken.
2. In BandControl auf **Zadig herunterladen** klicken und Zadig starten.
3. Menü **Options → List All Devices** aktivieren.
4. Den **USB-Stick** auswählen. Beim TP-Link UB500 zeigt Zadig die USB ID **`2357 0604`**. ⚠️ **Nicht** das eingebaute Bluetooth des PCs wählen. Im Zweifel den Stick ab- und wieder anstecken und schauen, welcher Eintrag verschwindet und wiederkommt.
5. Als Treiber **WinUSB** wählen und auf **Replace Driver** klicken.

Nach ein paar Sekunden zeigt BandControl bei Schritt 1 einen grünen Haken.
*Rückgängig:* Geräte-Manager → Stick → Gerät deinstallieren → Haken bei „Treiber entfernen“ → Stick neu einstecken.

### Schritt 2 – Mit Meta anmelden

Das Band akzeptiert nur Geräte, die über ein Meta-Konto als „Besitzer“ eingetragen sind (sonst macht das die Meta AI App). **Mit Meta anmelden** öffnet ein eigenes Anmeldefenster mit der echten Meta-Seite (`auth.meta.com`). Dort meldest du dich an – auch wenn du im Browser schon bei Meta angemeldet bist, fragt das Fenster noch einmal (es teilt bewusst keine Cookies mit deinem Browser). Nach dem Bestätigen schließt es sich von selbst. Dein Passwort geht nur an Meta; BandControl bekommt nur ein Sitzungs-Token, das mit Windows-Verschlüsselung (DPAPI) gespeichert wird.

*Falls das Anmeldefenster nicht starten kann* (WebView2 fehlt – auf Windows 11 eigentlich immer vorhanden), weicht BandControl auf deinen Browser aus. Fragt der Browser dann, ob er **„fb-viewapp“** öffnen darf: **Öffnen**.

### Schritt 3 – Band koppeln

- Beim ersten Mal **zurücksetzen**: Knopf ca. **16 Sekunden** halten.
- Dann Knopf ca. **3 Sekunden** halten, bis die LED blinkt.
- Band in die Nähe des Sticks legen. BandControl findet es, koppelt (ca. 10–30 s) und meldet **„Band erfolgreich gekoppelt!“**.

Danach verbindet sich BandControl bei jedem Start automatisch und nach Verbindungsabbrüchen von selbst wieder.

## Die Oberfläche

| Seite | Was du dort machst |
|---|---|
| **Übersicht** | Verbindungsstatus, Akku, Hand, Profil umschalten, Maus-Modus/Pause, letzte Geste und Aktion, aktuelle Belegung |
| **Einrichtung** | Stick, Meta-Anmeldung, Band koppeln / neu koppeln |
| **Belegung** | Jede Geste pro Profil belegen, Profile anlegen/umbenennen/duplizieren/löschen, „Überall“-Gesten, Maus-Modus-Gesten, Pinch + Drehen (Lautstärke, Scrollen, Zoom) |
| **Befehle** | Eigene Befehle aus mehreren Schritten bauen |
| **Einstellungen** | Hand, Zeigertempo und -ruhe, Drehregler, eigenes Foto vom Band, Autostart, Hinweise, Stick-Auswahl, Protokoll |
| **Updates & Info** | Nach Updates suchen und installieren |

Das Fenster schließen = BandControl läuft im **Infobereich** (unten rechts) weiter. Doppelklick auf das Symbol öffnet das Fenster wieder, Rechtsklick zeigt das Menü (Profil, Maus-Modus, Pause, Beenden).

**Statusfarben** (Symbol und Band-LED in der Übersicht): grau = nicht verbunden · grün = verbunden · blau = Maus-Modus · orange = pausiert · rot = Problem.

## Bild vom Band

In der Übersicht siehst du ein 3D-Modell des Neural Bands, dessen LED die Statusfarbe zeigt. Unter **Einstellungen → Darstellung → Eigenes Foto wählen …** kannst du stattdessen ein Foto von deinem eigenen Band verwenden. Es wird quadratisch zugeschnitten und bleibt nur auf deinem PC.

## Gesten belegen

Unter **Belegung** auf das Feld rechts neben einer Geste klicken. Es öffnet sich eine Liste mit Suchfeld:

- **Eingebaute Aktionen:** Desktops, Fenster, Kopieren/Einfügen, Browser-Tabs, Medien, Präsentation, Mausklicks …
- **Eigene Befehle** (siehe unten)
- **Eigene Tasten …:** beliebige Tastenkombination aufnehmen (z. B. Strg+Shift+T). Kombinationen mit der Win-Taste fängt Windows teils selbst ab – die kannst du im Feld auch eintippen, z. B. `win+shift+s`.
- **Profil wählen:** direkt zu einem bestimmten Profil springen.

Machst du eine Geste, während die Seite offen ist, leuchtet die passende Zeile kurz auf.

**Überall** gilt in jedem Profil und hat Vorrang. Standard: *Mittelfinger halten* = Maus-Modus an/aus, *Mittelfinger doppelt tippen* = nächstes Profil.

### Standard-Belegung

| Geste | Desktop | Präsentation | Maus-Modus |
|---|---|---|---|
| Daumen wischen ← / → | Vorheriger / nächster virtueller Desktop | Vorherige / nächste Folie | Zurück / Vorwärts |
| Daumen wischen ↑ | Aktive Anwendungen (Win+Tab) | Präsentation starten (F5) | Scrollen hoch |
| Daumen wischen ↓ | Zum letzten Fenster (Alt+Tab) | Präsentation beenden (Esc) | Scrollen runter |
| Zeigefinger tippen | – | Nächste Folie | Linksklick (halten = ziehen) |
| Zeigefinger doppelt tippen | Wiedergabe / Pause | Bildschirm schwarz | Doppelklick |
| Mittelfinger tippen | – | Vorherige Folie | Rechtsklick |
| Zeigefinger halten + drehen | Lautstärke | – | – |

Im **Maus-Modus** bewegt dein Unterarm den Zeiger (relativ wie eine Maus, schnelle Bewegungen werden beschleunigt). Tipp: Arm ruhig halten, bevor du klickst – BandControl hält den Zeiger beim Klick fest. Laufen Zeiger und Arm auseinander, schieb den Zeiger an den Bildschirmrand.

## Eigene Befehle

Unter **Befehle** mit **+** einen Befehl anlegen und Schritte hinzufügen. Die Schritte laufen der Reihe nach:

| Schritt | Beispiel |
|---|---|
| Tastenkombination | `ctrl+shift+esc` (mit **Aufnehmen**) |
| Text tippen | Deine E-Mail-Signatur (Umlaute und Emojis gehen) |
| Programm / Datei öffnen | `spotify.exe`, `C:\Präsentationen\Vortrag.pptx` (Ordner-Knopf zum Auswählen) |
| Webseite öffnen | `https://orf.at` |
| Konsolenbefehl | `shutdown /a` |
| Warten | `500` ms – z. B. bis ein Programm offen ist |
| Mausklick | Links, Rechts, Mitte, Doppelklick |

**Testen** führt den Befehl nach 3 Sekunden aus (Zeit, um das Zielfenster anzuklicken). Danach unter **Belegung** eine Geste wählen und den Befehl unter „Eigene Befehle“ nehmen. Alles wird automatisch gespeichert.

## Updates

BandControl sucht beim Start automatisch nach einer neuen Version (abschaltbar unter **Updates & Info**). Gibt es eine, erscheint links in der Seitenleiste **„Update verfügbar“** – ein Klick auf **Jetzt aktualisieren** genügt: BandControl lädt das Update von GitHub, prüft die Prüfsumme, installiert still und startet neu. Einstellungen, eigene Befehle und die Kopplung bleiben erhalten. Auch im Tray-Menü steht dann **„Update … installieren“**.

Alternativ einfach eine neuere `BandControl-Setup-….exe` über die alte drüber installieren.

## Fehlersuche

- **Schritt 1 bleibt rot („Kein Stick mit WinUSB-Treiber gefunden“):** Zadig-Schritt wiederholen. Startmenü → **BandControl USB-Prüfung** zeigt alle Bluetooth-Geräte, die BandControl sieht. Wird der falsche Stick genommen: unter Einstellungen → Bluetooth-Stick die ID eintragen (z. B. `2357:0604`).
- **Band wird nicht gefunden:** LED blinkt (Kopplungsmodus)? Nah am Stick? Beim ersten Mal vorher zurücksetzen (16 s).
- **„Das Band gehört zu einem anderen Meta-Konto“** oder **„Gespeicherte Identität abgelehnt“:** Band zurücksetzen (16 s) und unter Einrichtung **Band neu koppeln …** wählen.
- **Tasten kommen in einem Programm nicht an:** Programme, die als Administrator laufen, nehmen von normalen Programmen keine Eingaben an (Windows-Schutz).
- **Details:** Startmenü → **BandControl (Fehlersuche)** startet mit Konsole und ausführlichem Protokoll. Oder Einstellungen → **Protokoll öffnen**.

Bitte schick bei Problemen die letzten Zeilen aus dem Protokoll mit. Daran sieht man, an welchem Schritt (Stick, Kopplung, Handshake, Eingabe-Abo …) es hängt.

## Gut zu wissen

- **Inoffiziell:** Meta unterstützt das nicht. BandControl nutzt dieselben (nicht öffentlichen) Meta-Server wie die Meta AI App, um das Band einmalig auf deinen PC zu registrieren. Meta kann das jederzeit ändern oder sperren.
- **Das Band gehört danach diesem PC.** Für die Meta AI App oder eine Brille: Band zurücksetzen (16 s) und dort neu koppeln.
- **Was gespeichert wird** (alles in `%APPDATA%\BandControl`): der Besitzer-Schlüssel dieses PCs und das Meta-Sitzungs-Token (beide mit Windows DPAPI verschlüsselt), die Bluetooth-Kopplung, deine Einstellungen und Befehle (`config.json`) und das Protokoll. Beim Deinstallieren fragt BandControl, ob dieser Ordner mit gelöscht werden soll.
- Credits: Protokoll aus [Kinesis](https://github.com/callbacked/kinesis) (MIT), Bluetooth-Stack [Bumble](https://github.com/google/bumble) (Apache 2.0), Oberfläche [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) (MIT). Siehe `LICENSE.txt`.

---

## Für Entwickler: aus dem Quellcode

- Ohne Installer starten: `install.bat` (legt `.venv` an), dann `BandControl.pyw` bzw. `debug.bat`.
- Tests: `.venv\Scripts\python -m pytest -q tests`
- **Installer bauen:** `build.bat` → `dist\BandControl-Setup-<Version>.exe` (+ `.sha256`). Installiert Inno Setup bei Bedarf per winget.
- **Update veröffentlichen:** Version in `bandcontrol\__init__.py` erhöhen → `build.bat` → `powershell -ExecutionPolicy Bypass -File packaging\release.ps1 -Notes "Was ist neu"` (braucht die GitHub CLI `gh`). Das GitHub-Repository („besitzer/name“) muss in der App unter Updates & Info eingetragen sein oder als `DEFAULT_REPO` in `bandcontrol\updater.py` stehen.
