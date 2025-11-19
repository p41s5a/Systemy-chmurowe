from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")  # Twój key: K82864339488957
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"


# -------------------------------------------------
#  🔥 Funkcja WYCIĄGAJĄCA PRAWDZIWY NUMER TABLICY
# -------------------------------------------------
def parse_plate(text):
    if not text:
        return None

    text = text.upper()
    text = text.replace("\n", " ").replace(" ", "")

    # --- REGEXY ZE STAREGO GOOGLE VISION API ---
    classic_pattern = r"\b([A-Z]{2,3}\d[A-Z0-9]{4,5}|[A-Z]{2,3}[1-9][A-Z][0-9]{3}|[A-Z]{2,3}[1-9][A-Z]{2}[0-9]{2})\b"

    short_patterns = [
        r"[A-Z]\d{3}",
        r"[A-Z]\d{2}[A-Z]",
        r"[A-Z][1-9][A-Z][1-9]",
        r"[A-Z][A-Z]\d{2}",
        r"[A-Z][1-9][A-Z]{2}",
        r"[A-Z][A-Z]{2}[1-9]",
        r"[A-Z][A-Z][1-9][A-Z]",
    ]

    motorcycle_pattern = r"\b([A-Z]{2}\d{4}|[A-Z]{2}\d{3}[A-Z]|[A-Z]{2}\d{2}[A-Z]\d|[A-Z]{2}[1-9][A-Z]{2}\d{2}|[A-Z]{2}[A-Z]\d{3}|[A-Z]{2}[A-Z]{2}[A-Z0-9]{2})\b"

    individual_pattern = r"\b([A-Z]\d{3,5}[A-Z]{1,2})\b"

    combined = (
        classic_pattern + "|" +
        "|".join(short_patterns) + "|" +
        motorcycle_pattern + "|" +
        individual_pattern
    )

    match = re.search(combined, text)

    if match:
        return match.group(0)

    # fallback: zostaw tylko A-Z0-9
    cleaned = re.sub(r"[^A-Z0-9]", "", text)

    if 4 <= len(cleaned) <= 8:
        return cleaned

    return None


# -------------------------------------------------
# OCR – OCR.SPACE
# -------------------------------------------------
def run_ocr(image_bytes):
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    try:
        response = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",
                "scale": True,
                "OCREngine": 2
            },
            timeout=40
        )
    except Exception as e:
        print("Błąd połączenia z OCR.space:", e)
        return None

    try:
        result = response.json()
        raw = result["ParsedResults"][0]["ParsedText"]
    except:
        print("Błąd JSON OCR:", result)
        return None

    # 🔥 tutaj zaczyna działać inteligentny parser tablic
    plate = parse_plate(raw)
    return plate


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate):
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase")
        return None

    url = f"{SUPABASE_URL}/rest/v1/{SUPABASE_TABLE}"

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json"
    }

    params = {
        "Numer_rejestracyjny": f"eq.{plate}",
        "limit": 1
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
        rows = resp.json()
    except Exception as e:
        print("Błąd Supabase:", e)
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

        plate = run_ocr(image_bytes)

        if not plate:
            flash("Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        registration_number = plate
        vehicle_data = lookup_vehicle(plate)

        if not vehicle_data:
            flash(f"Brak danych dla pojazdu {plate}.", "warning")

    return render_template("index.html",
                           registration_number=registration_number,
                           vehicle_data=vehicle_data)


# -------------------------------------------------
# API /process – wersja JSON
# -------------------------------------------------
@app.route("/api/process", methods=["POST"])
def api_process():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "no_file"}), 400

    plate = run_ocr(file.read())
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
# RUN
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)

