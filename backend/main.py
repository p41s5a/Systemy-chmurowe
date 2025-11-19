from flask import Flask, request, jsonify, render_template, flash
import os
import re
import requests
import logging

# -------------------------------------------------
# LOGGING
# -------------------------------------------------
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API (z ENV)
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")      # klucz OCR.space
SUPABASE_URL = os.environ.get("SUPABASE_URL")    # np. https://ywc...supabase.co
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")    # anon public key
SUPABASE_TABLE = "Pojazdy"

log.info("=== START APLIKACJI ===")
log.info("OCR_API_KEY set: %s", bool(OCR_API_KEY))
log.info("SUPABASE_URL: %s", SUPABASE_URL)
log.info("SUPABASE_KEY set: %s", bool(SUPABASE_KEY))


# -------------------------------------------------
# Regex do wyciągania polskich tablic
# (Twoja logika z Vision API)
# -------------------------------------------------
def extract_polish_plate(full_text: str) -> str | None:
    if not full_text:
        return None

    full_text = full_text.upper()

    classic_pattern = (
        r"\b("
        r"[A-Z]{2,3}\s?\d[A-Z0-9]{4,5}"
        r"|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}"
        r"|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2}"
        r")\b"
    )

    short_patterns = [
        r"[A-Z]\s?\d{3}",
        r"[A-Z]\s?\d{2}[A-Z]",
        r"[A-Z]\s?[1-9][A-Z][1-9]",
        r"[A-Z]\s?[A-Z]\d{2}",
        r"[A-Z]\s?[1-9][A-Z]{2}",
        r"[A-Z]\s?[A-Z]{2}[1-9]",
        r"[A-Z]\s?[A-Z][1-9][A-Z]",
    ]

    motorcycle_pattern = (
        r"\b("
        r"[A-Z]{2}\s?\d{4}"
        r"|[A-Z]{2}\s?\d{3}[A-Z]"
        r"|[A-Z]{2}\s?\d{2}[A-Z]\d{1}"
        r"|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}"
        r"|[A-Z]{2}\s?[A-Z]\d{3}"
        r"|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2}"
        r")\b"
    )

    individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"
    short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"

    combined_pattern = (
        "("
        + classic_pattern
        + "|"
        + short_pattern
        + "|"
        + motorcycle_pattern
        + "|"
        + individual_pattern
        + ")"
    )

    match = re.search(combined_pattern, full_text)
    if match:
        plate = match.group(0).replace(" ", "")
        log.info("Regex znalazł tablicę: %s", plate)
        return plate
    log.info("Regex NIE znalazł tablicy w tekście OCR")
    return None


# -------------------------------------------------
# OCR – OCR.SPACE
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        log.error("Brak OCR_API_KEY w ENV")
        return None

    try:
        resp = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "pol",
                "scale": True,
                "OCREngine": 2,
            },
            timeout=40,
        )
    except Exception as e:
        log.exception("Błąd połączenia z OCR.space: %s", e)
        return None

    try:
        result = resp.json()
    except Exception as e:
        log.exception("Zły JSON z OCR.space: %s", e)
        return None

    try:
        raw_text = result["ParsedResults"][0]["ParsedText"]
    except Exception as e:
        log.exception("ParsedText nie znaleziony w OCR.space: %s", e)
        log.info("Pełna odpowiedź OCR: %s", result)
        return None

    log.info("OCR RAW TEXT: %r", raw_text)

    plate = extract_polish_plate(raw_text)
    log.info("OCR EXTRACTED PLATE: %s", plate)
    return plate


# -------------------------------------------------
# Pomocniczo: zbuduj prawidłowy URL do REST
# -------------------------------------------------
def get_supabase_rest_url() -> str | None:
    if not SUPABASE_URL:
        return None
    base = SUPABASE_URL.rstrip("/")
    # jeśli ktoś podał już /rest/v1 – nie dodajemy drugi raz
    if base.endswith("/rest/v1"):
        return base
    return base + "/rest/v1"


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):
    if not SUPABASE_URL or not SUPABASE_KEY:
        log.error("Brak SUPABASE_URL lub SUPABASE_KEY")
        return None

    rest_base = get_supabase_rest_url()
    if not rest_base:
        log.error("Nie udało się zbudować REST URL dla Supabase")
        return None

    # normalizacja tablicy, na wszelki wypadek
    normalized_plate = plate.strip().upper()
    log.info("Szukam w Supabase numeru: %s", normalized_plate)

    url = f"{rest_base}/{SUPABASE_TABLE}"

    params = {
        "Numer_rejestracyjny": f"eq.{normalized_plate}",
        "select": "*",
        "limit": 1,
    }

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    log.info("Supabase URL: %s", url)
    log.info("Supabase params: %s", params)

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        log.exception("Błąd połączenia z Supabase: %s", e)
        return None

    log.info("Supabase status: %s", resp.status_code)
    log.info("Supabase body (pierwsze 500 znaków): %s", resp.text[:500])

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        log.exception("Niepoprawny JSON z Supabase: %s", e)
        return None

    log.info("Supabase rows: %s", rows)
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

        registration_number = plate

        data = lookup_vehicle(plate)
        vehicle_data = data

        if not data:
            flash(f"Brak danych dla pojazdu {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data,
    )


# -------------------------------------------------
# API /process – JSON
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
