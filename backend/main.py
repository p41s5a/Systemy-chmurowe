from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re
from io import BytesIO
from PIL import Image, ImageOps, ImageFilter

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")  # K82864339488957 na Renderze

SUPABASE_URL = os.environ.get("SUPABASE_URL")   # np. https://ywcojteddktatfxbydqcq.supabase.co
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")   # anon public key
SUPABASE_TABLE = "Pojazdy"


# -------------------------------------------------
# POMOCNICZE – normalizacja tablicy
# -------------------------------------------------
def normalize_plate(s: str | None) -> str:
    """Zamienia string na wielkie litery i zostawia tylko A-Z i 0-9."""
    if not s:
        return ""
    return re.sub(r"[^A-Z0-9]", "", s.upper())


# Regex na polskie tablice (klasyczne + indywidualne + motocyklowe + krótkie)
classic_pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"

short_patterns = [
    r"[A-Z]\s?\d{3}",           # X 123
    r"[A-Z]\s?\d{2}[A-Z]",      # X 12A
    r"[A-Z]\s?[1-9][A-Z][1-9]", # X 1A2
    r"[A-Z]\s?[A-Z]\d{2}",      # X A12
    r"[A-Z]\s?[1-9][A-Z]{2}",   # X 1AC
    r"[A-Z]\s?[A-Z]{2}[1-9]",   # X AC1
    r"[A-Z]\s?[A-Z][1-9][A-Z]", # X A1C
]

motorcycle_pattern = r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"
individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"

short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"
combined_pattern = r"(" + classic_pattern + "|" + short_pattern + "|" + motorcycle_pattern + "|" + individual_pattern + r")"
PLATE_REGEX = re.compile(combined_pattern)


# -------------------------------------------------
# OCR – OCR.SPACE + regex na tablice
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    """Wysyła obraz do OCR.space, czyści wynik i wyciąga numer tablicy regexem."""
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    # (opcjonalnie) lekkie poprawienie obrazu – bez kadrowania na dół
    try:
        img = Image.open(BytesIO(image_bytes)).convert("L")  # szarość
        img = ImageOps.autocontrast(img)
        img = img.filter(ImageFilter.MedianFilter(size=3))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=95)
        processed_bytes = buf.getvalue()
    except Exception as e:
        print("Błąd Pillow, używam oryginalnego pliku:", e)
        processed_bytes = image_bytes

    try:
        response = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", processed_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",
                "scale": True,
                "OCREngine": 2,
            },
            timeout=40,
        )
    except Exception as e:
        print("Błąd połączenia z OCR.space:", e)
        return None

    try:
        result = response.json()
    except Exception as e:
        print("Zły JSON OCR:", e)
        print("RAW:", response.text[:300])
        return None

    try:
        raw_text = result["ParsedResults"][0]["ParsedText"]
    except Exception:
        print("ParsedText nie znaleziony:", result)
        return None

    text = raw_text.upper()
    print("OCR RAW TEXT:", repr(text))

    # Szukamy tablicy linia po linii
    plate = None
    for line in text.splitlines():
        m = PLATE_REGEX.search(line)
        if m:
            plate = normalize_plate(m.group(0))
            break

    # Jeśli nie znaleźliśmy w liniach – szukamy w całym tekście
    if not plate:
        m = PLATE_REGEX.search(text)
        if m:
            plate = normalize_plate(m.group(0))

    print("OCR WYBRANA TABLICA:", plate)
    return plate or None


# -------------------------------------------------
# Supabase – pobranie danych pojazdu
# -------------------------------------------------
def lookup_vehicle(plate: str):
    plate_norm = normalize_plate(plate)

    if not plate_norm:
        return None

    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase")
        return None

    url = f"{SUPABASE_URL}/rest/v1/{SUPABASE_TABLE}"

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    # ilike – nie wrażliwe na wielkość liter
    params = {
        "select": "*",
        "Numer_rejestracyjny": f"ilike.{plate_norm}",
        "limit": 1,
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("Błąd Supabase (połączenie):", e)
        return None

    print("SUPABASE DEBUG:", resp.status_code, resp.text[:200])

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Błąd parsowania JSON z Supabase:", e)
        return None

    if not rows:
        return None

    return rows[0]


# -------------------------------------------------
# STRONA GŁÓWNA
# -------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def index():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        file = request.files.get("file")
        if not file:
            flash("Nie wybrano pliku.", "error")
            return render_template("index.html")

        image_bytes = file.read()
        if not image_bytes:
            flash("Plik jest pusty.", "error")
            return render_template("index.html")

        plate = run_ocr(image_bytes)

        if not plate:
            flash("Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        data = lookup_vehicle(plate)

        registration_number = plate
        vehicle_data = data

        if not data:
            flash(f"Brak danych dla pojazdu {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data,
    )


# -------------------------------------------------
# API /process – wersja JSON
# -------------------------------------------------
@app.route("/api/process", methods=["POST"])
def api_process():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "no_file"}), 400

    image_bytes = file.read()
    if not image_bytes:
        return jsonify({"error": "empty_file"}), 400

    plate = run_ocr(image_bytes)
    if not plate:
        return jsonify({"error": "ocr_failed"}), 500

    data = lookup_vehicle(plate)
    return jsonify({"plate": plate, "vehicle": data})


# -------------------------------------------------
# HEALTH
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


# -------------------------------------------------
# RUN (lokalnie)
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
