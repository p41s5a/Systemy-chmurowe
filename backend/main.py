from flask import Flask, request, jsonify, render_template, flash
from paddleocr import PaddleOCR
import os
import requests

# -------------------------------------------------
# Konfiguracja aplikacji Flask
# -------------------------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev_secret_key")

# -------------------------------------------------
# Inicjalizacja PaddleOCR (model ładuje się 1 raz)
# -------------------------------------------------
ocr_model = PaddleOCR(
    use_angle_cls=True,
    lang='en'     # angielski model działa bardzo dobrze na tablicach PL/EU
)

# -------------------------------------------------
# Supabase – konfiguracja
# -------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"

# -------------------------------------------------
# Funkcja OCR – PaddleOCR lokalnie
# -------------------------------------------------
def run_ocr(image_bytes):

    # zapisujemy obraz tymczasowo
    temp_path = "temp_upload.jpg"
    with open(temp_path, "wb") as f:
        f.write(image_bytes)

    try:
        result = ocr_model.ocr(temp_path, cls=True)
    except Exception as e:
        print("❌ PaddleOCR error:", e)
        return None

    if not result or not result[0]:
        print("❌ PaddleOCR no result")
        return None

    # wynik jest typu:
    # [[ [bbox], [text, confidence] ]]
    try:
        text = result[0][1][0]
    except:
        return None

    if not text:
        return None

    # usuwamy spacje, nowe linie, itp.
    text = text.replace(" ", "").strip()
    return text


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):

    if not SUPABASE_URL or not SUPABASE_KEY:
        print("❌ Brak kluczy Supabase")
        return None

    url = f"{SUPABASE_URL}/rest/v1/{SUPABASE_TABLE}"
    params = {
        "Numer_rejestracyjny": f"eq.{plate}",
        "limit": 1,
    }
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    try:
        resp = requests.get(url, headers=headers, params=params)
    except Exception as e:
        print("❌ Błąd zapytania Supabase:", e)
        return None

    if resp.status_code not in (200, 206):
        print("❌ Supabase HTTP error:", resp.status_code, resp.text[:200])
        return None

    rows = resp.json()
    if not rows:
        return None

    return rows[0]


# -------------------------------------------------
# Widok główny – formularz HTML
# -------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def index():

    registration_number = None
    vehicle_data = None

    if request.method == "POST":

        if "file" not in request.files:
            flash("Nie przesłano pliku.", "error")
            return render_template("index.html")

        file = request.files["file"]
        img_bytes = file.read()

        if not img_bytes:
            flash("Plik jest pusty.", "error")
            return render_template("index.html")

        # OCR – PaddleOCR
        plate = run_ocr(img_bytes)

        if not plate:
            flash("Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        registration_number = plate

        # zapytanie do Supabase
        vehicle_data = lookup_vehicle(plate)

        if not vehicle_data:
            flash(f"Nie znaleziono danych pojazdu o numerze {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data,
    )


# -------------------------------------------------
# API JSON – opcjonalne
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/api/process", methods=["POST"])
def api_process():
    if "file" not in request.files:
        return jsonify({"error": "no_file"}), 400

    img_bytes = request.files["file"].read()

    plate = run_ocr(img_bytes)
    if not plate:
        return jsonify({"error": "ocr_failed"}), 500

    data = lookup_vehicle(plate)
    return jsonify({"plate": plate, "vehicle": data})


# -------------------------------------------------
# Uruchomienie lokalne
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)

