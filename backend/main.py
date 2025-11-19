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
OCR_API_KEY = os.environ.get("OCR_API_KEY")  # K82864339488957 w Renderze
SUPABASE_URL = os.environ.get("SUPABASE_URL")  # np. https://ywcojteddktatfxbydqcq.supabase.co
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")  # anon public key
SUPABASE_TABLE = "Pojazdy"

# -------------------------------------------------
# REGEX – POLSKIE TABLICE (z Twojego starego kodu)
# -------------------------------------------------
classic_pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"

short_patterns = [
    r"[A-Z]\s?\d{3}",             # X 123
    r"[A-Z]\s?\d{2}[A-Z]",        # X 12A
    r"[A-Z]\s?[1-9][A-Z][1-9]",   # X 1A2
    r"[A-Z]\s?[A-Z]\d{2}",        # X A12
    r"[A-Z]\s?[1-9][A-Z]{2}",     # X 1AC
    r"[A-Z]\s?[A-Z]{2}[1-9]",     # X AC1
    r"[A-Z]\s?[A-Z][1-9][A-Z]",   # X A1C
]

motorcycle_pattern = r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"

individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"

short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"

combined_pattern = r"(" + classic_pattern + "|" + short_pattern + "|" + motorcycle_pattern + "|" + individual_pattern + r")"
COMBINED_RE = re.compile(combined_pattern)


def extract_plate_from_text(text: str) -> str | None:
    """Wyciąga numer tablicy z pełnego tekstu OCR."""
    if not text:
        return None

    upper = text.upper()
    match = COMBINED_RE.search(upper)
    if not match:
        print("REGEX: nie znaleziono tablicy w tekście:", repr(upper))
        return None

    plate = match.group(0).replace(" ", "")
    print("REGEX: dopasowana tablica:", plate)
    return plate


# -------------------------------------------------
# OCR – OCR.SPACE + preprocessing (PIL)
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych środowiskowych!")
        return None

    # 1. Preprocessing obrazu (PIL) – to jest tylko „dopieszczanie”
    try:
        img = Image.open(BytesIO(image_bytes))
        img = ImageOps.exif_transpose(img)      # poprawny obrót
        img = img.convert("L")                  # szarości
        img = ImageOps.autocontrast(img, 5)     # kontrast
        img = img.filter(ImageFilter.MedianFilter(3))
        buf = BytesIO()
        img.save(buf, format="JPEG")
        processed_bytes = buf.getvalue()
    except Exception as e:
        print("PIL: błąd preprocessingu, lecimy na surowych danych:", e)
        processed_bytes = image_bytes

    # 2. Wywołanie OCR.space
    try:
        resp = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", processed_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",
                "scale": True,
                "OCREngine": 2
            },
            timeout=45,
        )
    except Exception as e:
        print("Błąd połączenia z OCR.space:", e)
        return None

    try:
        data = resp.json()
    except Exception as e:
        print("OCR JSON error:", e, resp.text[:300])
        return None

    try:
        raw_text = data["ParsedResults"][0]["ParsedText"]
    except Exception as e:
        print("Brak ParsedText w odpowiedzi OCR:", e, data)
        return None

    print("RAW OCR TEXT:", repr(raw_text))

    # 3. Wyciąganie tablicy regexem
    plate = extract_plate_from_text(raw_text)
    if not plate:
        return None

    plate = plate.upper().strip()
    print("OCR FINAL PLATE:", plate)
    return plate


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase (URL / KEY)")
        return None

    # UWAGA: tu *musi* być bez /rest/v1 na końcu w zmiennej,
    # więc dokładamy /rest/v1 dopiero tutaj:
    url = f"{SUPABASE_URL.rstrip('/')}/rest/v1/{SUPABASE_TABLE}"

    # Wszystko w UPPERCASE – w bazie też masz wielkie litery
    plate_upper = plate.upper().strip()
    print("SUPABASE: szukam tablicy:", plate_upper)

    params = {
        "Numer_rejestracyjny": f"eq.{plate_upper}",
        "select": "*",
        "limit": 1,
    }

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("Błąd HTTP do Supabase:", e)
        return None

    print("SUPABASE STATUS:", resp.status_code)
    print("SUPABASE RAW:", resp.text[:300])

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Błąd JSON z Supabase:", e)
        return None

    if not rows:
        print("SUPABASE: brak wierszy dla", plate_upper)
        return None

    row = rows[0]
    print("SUPABASE: znaleziono rekord:", row)
    return row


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
            flash("Nie udało się odczytać numeru rejestracyjnego z obrazu.", "error")
            return render_template("index.html")

        registration_number = plate
        vehicle_data = lookup_vehicle(plate)

        if not vehicle_data:
            flash(f"Brak danych dla pojazdu {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data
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
