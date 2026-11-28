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
6. **Motiv sichtbar machen**: Schriftzug, Herz, Kreis oder eigene Maske in voller Farbe, Hintergrund abgedunkelt, aufgehellt oder monochrom.
7. **Ausgeben**: JPEG und PDF in Druckgröße, eine Vorschau und `*_auswahl.csv` (welches Bild verwendet wurde, warum eines aussortiert wurde).

## Installation

```bash
git clone https://github.com/lix-src/tessera.git
cd tessera
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.9 oder neuer. Das virtuelle Environment (`.venv`) ist nötig, wenn `pip` auf deinem System `externally-managed-environment` meldet, z. B. bei Homebrew-Python auf dem Mac. In jedem neuen Terminal vorher `source .venv/bin/activate` ausführen.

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
| `--dim 0..1` | Stärke der Abdunklung außerhalb des Motivs: 1 = voll (Standard), 0,6 = sanft, 0,35 = kaum noch Schrift |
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
