from flask import Flask, request, jsonify, render_template, flash
import os
import re
import requests

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")      # klucz OCR.space
SUPABASE_URL = os.environ.get("SUPABASE_URL")    # np. https://ywc...supabase.co
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")    # anon public key
SUPABASE_TABLE = "Pojazdy"


# -------------------------------------------------
# Regex do wyciągania polskich tablic
# (Twój stary, tylko bez anotacji typu, żeby wszędzie działał)
# -------------------------------------------------
def extract_polish_plate(full_text):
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
        r"[A-Z]\s?\d{3}",             # X 123
        r"[A-Z]\s?\d{2}[A-Z]",        # X 12A
        r"[A-Z]\s?[1-9][A-Z][1-9]",   # X 1A2
        r"[A-Z]\s?[A-Z]\d{2}",        # X A12
        r"[A-Z]\s?[1-9][A-Z]{2}",     # X 1AC
        r"[A-Z]\s?[A-Z]{2}[1-9]",     # X AC1
        r"[A-Z]\s?[A-Z][1-9][A-Z]",   # X A1C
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
        return match.group(0).replace(" ", "")
    return None


# -------------------------------------------------
# OCR – OCR.SPACE
# -------------------------------------------------
def run_ocr(image_bytes):
    if not OCR_API_KEY:
        print("❌ Brak OCR_API_KEY w zmiennych środowiskowych")
        return None

    try:
        resp = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",   # same litery/cyfry, język bez znaczenia
                "scale": True,
                "OCREngine": 2,
            },
            timeout=40,
        )
    except Exception as e:
        print("❌ Błąd połączenia z OCR.space:", e)
        return None

    try:
        result = resp.json()
    except Exception as e:
        print("❌ Zły JSON z OCR.space:", e)
        return None

    try:
        raw_text = result["ParsedResults"][0]["ParsedText"]
    except Exception as e:
        print("❌ ParsedText nie znaleziony w OCR.space:", e, "FULL:", result)
        return None

    print("📝 OCR RAW TEXT:", repr(raw_text))

    plate = extract_polish_plate(raw_text)
    print("🔎 OCR EXTRACTED PLATE:", plate)
    return plate


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate):
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("❌ Brak SUPABASE_URL lub SUPABASE_KEY")
        return None

    # Upewnij się, że w SUPABASE_URL NIE ma już /rest/v1
    # powinno być dokładnie: https://...supabase.co
    base = SUPABASE_URL.rstrip("/")
    url = f"{base}/rest/v1/{SUPABASE_TABLE}"

    # czyścimy spacje i robimy wielkie litery (tak jak w CSV)
    plate_query = plate.replace(" ", "").upper()

    params = {
        "Numer_rejestracyjny": f"eq.{plate_query}",
        "select": "*",
    }

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    print("🌐 Supabase request URL:", url)
    print("🌐 Supabase params:", params)

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("❌ Błąd połączenia z Supabase:", e)
        return None

    print("🌐 Supabase status:", resp.status_code)
    print("🌐 Supabase body:", resp.text[:500])

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("❌ Niepoprawny JSON z Supabase:", e)
        return None

    print("📦 Supabase rows:", rows)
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
