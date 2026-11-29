# tessera

*Tessera* ist das lateinische Wort für den einzelnen Mosaikstein. Dieses Skript baut aus Hunderten oder Tausenden Fotos ein **Foto-Mosaik mit Schriftzug oder Form** in Druckgröße, z. B. für eine Plane, ein Poster oder eine Leinwand.

Die Fotos können alles sein: Essen, Autos, Tiere, Urlaub, Familie, Kinderzeichnungen, Screenshots. Sie kommen aus einem [Immich](https://immich.app)-Album oder einfach aus einem Ordner.

![Beispiel: TESSERA aus Testbildern](docs/beispiel.jpg)

*Beispiel mit künstlichen Testbildern. Der Schriftzug steht in voller Farbe, der Rest ist abgedunkelt.*

## Was das Skript macht

1. **Bilder holen** aus einem Immich-Album (per API) oder aus einem Ordner.
2. **Aussortieren**: unscharfe, zu dunkle oder zu helle Bilder und Dubletten (Perceptual Hash) fliegen raus.
3. **Besten auswählen** nach Schärfe und Farbigkeit.
4. **Anordnen** im Farbverlauf: Farbton von links nach rechts, hell oben und dunkel unten.
5. **Formate berücksichtigen** (`--layout mixed`): Quer-, Hoch- und Quadratformate bekommen passend geformte Felder. Das Ganze wirkt bewusst etwas chaotisch.
6. **Motiv sichtbar machen**, wahlweise auf zwei Arten:
   - `--render dim` (Standard): Schriftzug, Herz, Kreis oder eigene Maske in voller Farbe, Hintergrund abgedunkelt, aufgehellt oder monochrom.
   - `--render color`: Die Bilder werden nach ihrer Farbe verteilt, sodass das Motiv aus den Farben der Bilder selbst entsteht (siehe unten).
7. **Ausgeben**: JPEG und PDF in Druckgröße, eine Vorschau und `*_auswahl.csv` (welches Bild verwendet wurde, warum eines aussortiert wurde).

## Installation

```bash
git clone https://github.com/lix-src/tessera.git
cd tessera
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.9 oder neuer. `pillow-heif` ist optional und nur für HEIC-Fotos (iPhone) nötig. Das virtuelle Environment (`.venv`) ist nötig, wenn `pip` auf deinem System `externally-managed-environment` meldet, z. B. bei Homebrew-Python auf dem Mac. In jedem neuen Terminal vorher `source .venv/bin/activate` ausführen.

## Windows-Programm mit Oberfläche

Für Windows gibt es `Tessera.exe`: ein einzelnes Programm mit grafischer Oberfläche, ohne Python-Installation. Alle Abhängigkeiten (Python, Pillow, NumPy, HEIC-Unterstützung) sind enthalten.

**Herunterladen:** auf GitHub unter *Actions → Windows-EXE bauen → letzter erfolgreicher Lauf → Artifacts → Tessera-Windows* (ZIP mit der EXE). Bei einem Versions-Tag (`v1.0` usw.) liegt die EXE zusätzlich unter *Releases*.

**Bedienung:** Die Reiter *Quelle, Motiv, Layout, Darstellung, Filter, Ausgabe* enthalten alle Parameter der Kommandozeile mit Erklärung. *Mosaik erstellen* startet, das Protokoll zeigt den Fortschritt, danach öffnet *Vorschau öffnen* das Ergebnis. Die Einstellungen werden in `%USERPROFILE%\.tessera_gui.json` gemerkt (der Immich-API-Key nicht). *Befehl kopieren* legt den passenden Kommandozeilen-Befehl in die Zwischenablage.

Hinweis: Die EXE ist nicht signiert. Windows SmartScreen warnt deshalb beim ersten Start; über *Weitere Informationen → Trotzdem ausführen* lässt sie sich starten.

Die Oberfläche läuft auch ohne EXE auf jedem System mit Python: `python3 tessera_gui.py` (unter Linux ggf. vorher `sudo apt install python3-tk`).

## Benutzung

Aus einem Immich-Album (API-Key unter *Kontoeinstellungen → API-Schlüssel*):

```bash
export IMMICH_API_KEY=dein-schluessel
python3 tessera.py --immich https://immich.example.de --album "Autos" \
    --text "FAST\nCARS" --cols 42 --out mosaik
```

Aus einem Ordner:

```bash
python3 tessera.py --input-dir ./fotos --text "HELLO" --out mosaik
python3 tessera.py --input-dir ./fotos --shape heart --background light --out herz
python3 tessera.py --input-dir ./fotos --mask meine_form.png --out form
```

Der Album-Name darf auch ein eindeutiger Teilname sein, alternativ geht die Album-ID. Geteilte Alben werden mitgefunden. Zum Testen reichen `--dpi 40 --cols 30`, das ist in Sekunden fertig.

Tipp: Lege in Immich vorher ein Album an, z. B. über die Suche nach „Katze“ oder „Auto“. Dann alles markieren und zum Album hinzufügen.

## Farbdarstellung (`--render color`)

![Beispiel: TESSERA in Farbdarstellung](docs/beispiel_farbe.jpg)

*Gleiche Testbilder: Die hellen Bilder bilden den Schriftzug, die dunkleren den Hintergrund.*

Statt den Hintergrund abzudunkeln, wertet das Skript die mittlere Farbe jedes Bildes aus und setzt jedes Bild dorthin, wo seine Farbe am besten passt:

1. Jedes Feld bekommt eine **Zielfarbe**: Motivfarbe, Hintergrundfarbe oder an den Buchstabenkanten eine Mischung.
2. Die Bilder werden so verteilt, dass ihre Farbe möglichst nah an der Zielfarbe liegt (Delta E im Lab-Farbraum). Bilder werden erst dann mehrfach verwendet, wenn es zu wenige gibt.
3. **Nicht genug passende Bilder?** Dann wird ein Bild nur so weit **leicht eingefärbt**, wie nötig (`--tint`, `--tolerance`). Bilder, durch die eine Buchstabenkante läuft, werden etwas stärker angeglichen (`--edge`), damit die Kante scharf bleibt.
4. Reicht das immer noch nicht für einen lesbaren Schriftzug, wird die dunklere Seite **zusätzlich abgedunkelt**, bis der Helligkeitsabstand `--min-contrast` erreicht ist. Optional kann mit `--dim` zusätzlich die klassische Abdunklung beigemischt werden.

Ohne Farbangabe (`auto`) teilt das Skript die Bilder nach Helligkeit auf: Die hellsten bilden das Motiv, die übrigen den Hintergrund. Dabei zählt nur die Helligkeit, die Farbtöne der Fotos bleiben erhalten. Mit festen Farben wird auch der Farbton angeglichen:

```bash
# automatisch: helle Bilder = Schrift, dunkle = Hintergrund
python3 tessera.py --input-dir ./fotos --text "HELLO" --render color --out mosaik

# feste Farben: gelbe Schrift auf blauem Grund
python3 tessera.py --input-dir ./fotos --text "HELLO" --render color \
    --text-color "#f0c020" --bg-color "#203060" --out mosaik

# rotes Herz, Hintergrund automatisch
python3 tessera.py --input-dir ./fotos --shape heart --render color --text-color red --out herz
```

Je mehr Bilder es gibt und je unterschiedlicher sie in Farbe und Helligkeit sind, desto weniger muss eingefärbt werden. Das Skript gibt dazu die mittlere Farbabweichung und die Zahl eingefärbter Bilder aus. `--tint 0` schaltet das Einfärben ab, `--min-contrast 0` das zusätzliche Abdunkeln.

## Wichtige Optionen

| Option | Bedeutung |
|---|---|
| `--text "A\nB"` | Schriftzug, `\n` für Zeilenumbruch |
| `--shape heart\|circle` | eingebaute Form |
| `--mask datei.png` | eigene Maske, weiß = Motiv |
| `--width-cm`, `--height-cm` | Druckformat, Standard 150 × 100 |
| `--cols` | Bilder pro Reihe, bestimmt die Bildgröße (36 → 4,2 cm, 42 → 3,6 cm) |
| `--dpi` | Druckauflösung, für Plane reichen 100–150 |
| `--layout mixed\|squares` | gemischte Formate oder alles quadratisch |
| `--seed N` | andere Anordnung bei gleichen Fotos |
| `--background dark\|light\|mono` | Look außerhalb des Motivs |
| `--dim 0..1` | Stärke der Abdunklung außerhalb des Motivs: 1 = voll (Standard), 0,6 = sanft, 0,35 = kaum noch Schrift. Bei `--render color` standardmäßig 0 |
| `--render dim\|color` | Motiv durch Abdunkeln (Standard) oder durch die Farben der Bilder |
| `--text-color`, `--bg-color` | Zielfarben bei `--render color`, z. B. `"#f0c020"`, `red` oder `auto` (Standard) |
| `--text-tone light\|dark` | bei `auto`: Motiv aus hellen (Standard) oder dunklen Bildern |
| `--tint 0..1` | höchstens so stark werden unpassende Bilder eingefärbt (Standard 0,5) |
| `--tolerance` | Farbabweichung (Delta E), die ohne Einfärben akzeptiert wird (Standard 12) |
| `--edge 0..1` | Mindest-Angleichung für Bilder auf der Motivkante (Standard 0,4) |
| `--min-contrast` | Mindest-Helligkeitsabstand Motiv/Hintergrund (L\*, Standard 50, 0 = aus) |
| `--gap-mm`, `--gap-color` | Fuge zwischen den Bildern |
| `--drop-blurry 0.15` | Anteil der unschärfsten Bilder, der verworfen wird |

## Wie viele Bilder sind sinnvoll?

Ein Bild sollte mindestens 4–5 cm groß sein, damit man bei Armlänge noch erkennt, was drauf ist. Aus 1–2 m Abstand gehen auch 3–4 cm. Bei 150 × 100 cm sind das grob 600 bis 1.200 Bilder. Mehr wird zur reinen Textur.

## Druck-Checkliste

- Druckerei nach Dateiformat (PDF/TIFF/JPG), Farbprofil (sRGB oder ICC) und Auflösung fragen. 100 dpi reichen bei Plane.
- Beschnitt und Saum/Ösen einplanen: 3–5 cm am Rand bleiben ungenutzt.
- Vorab einen Ausschnitt in Originalgröße (z. B. 30 × 20 cm) ausdrucken und aus der späteren Betrachtungsentfernung ansehen.

## Lizenz

MIT, siehe [LICENSE](LICENSE).

## Fehlersuche (Immich)

- **HTTP 401/403:** API-Key falsch oder ohne Rechte. Beim Erstellen „Alle“ wählen oder mindestens `album.read`, `asset.read`, `asset.view`.
- **„Album nicht gefunden“:** Die Fehlermeldung listet alle Alben, die der Key sieht. Gehört das Album einem anderen Benutzer, brauchst du dessen Key oder das Album muss mit dir geteilt sein.
- **0 Bilder:** Das Album enthält nur Videos, oder der Key hat kein `asset.read`.
- **„Keine JSON-Antwort“:** Die URL zeigt nicht direkt auf Immich (Reverse-Proxy-Unterpfad?).
