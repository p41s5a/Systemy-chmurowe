from flask import Flask, request, jsonify, render_template, flash
import requests
import os

# -------------------------------------------------
# Konfiguracja aplikacji Flask
# -------------------------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev_secret_key")

# -------------------------------------------------
# Konfiguracja usług zewnętrznych (Supabase + HF)
# -------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"

# 🔥 MODEL KTÓRY DZIAŁA
HUGGINGFACE_OCR_URL = "https://router.huggingface.co/hf-inference/models/microsoft/trocr-small-printed"
HUGGINGFACE_TOKEN = os.environ.get("HUGGINGFACE_TOKEN")


# -------------------------------------------------
# Funkcja: OCR z HuggingFace
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    """Wysyła obraz do modelu OCR na HuggingFace i zwraca numer rejestracyjny."""

    if not HUGGINGFACE_TOKEN:
        print("❌ Brak HUGGINGFACE_TOKEN")
        return None

    headers = {
        "Authorization": f"Bearer {HUGGINGFACE_TOKEN}",
        "Content-Type": "application/octet-stream"
    }

    try:
        resp = requests.post(
            HUGGINGFACE_OCR_URL,
            headers=headers,
            data=image_bytes,
            timeout=60,
        )
    except Exception as e:
        print("❌ Błąd połączenia z HuggingFace:", e)
        return None

    # 🔥 DEBUG — zobaczymy dokładnie co zwraca model
    print("HF RAW RESPONSE:", resp.text)

    # próba JSON
    try:
        data = resp.json()
    except Exception as e:
        print("❌ JSON parse error:", e)
        return None

    # Format expected: [{"generated_text": "ABC123"}]
    if isinstance(data, list) and len(data) > 0:
        text = data[0].get("generated_text", "")
        text = text.replace(" ", "").strip()
        return text if text else None

    print("❌ HF ERROR:", data)
    return None


# -------------------------------------------------
# Funkcja: Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("❌ Brak SUPABASE_URL lub SUPABASE_KEY")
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
        resp = requests.get(url, headers=headers, params=params, timeout=30)
    except Exception as e:
        print("❌ Błąd połączenia z Supabase:", e)
        return None

    if resp.status_code not in (200, 206):
        print("❌ Supabase error:", resp.status_code, resp.text)
        return None

    try:
        rows = resp.json()
    except:
        print("❌ Supabase JSON parse error:", resp.text)
        return None

    if not rows:
        return None

    return rows[0]


# -------------------------------------------------
# Strona główna (HTML)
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

        if not file.filename:
            flash("Nie wybrano pliku.", "error")
            return render_template("index.html")

        image_bytes = file.read()

        if not image_bytes:
            flash("Plik jest pusty.", "error")
            return render_template("index.html")

        # OCR
        plate = run_ocr(image_bytes)

        if not plate:
            flash("❌ Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        # Supabase lookup
        data = lookup_vehicle(plate)

        registration_number = plate
        vehicle_data = data

        if not data:
            flash(f"Brak danych pojazdu {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data,
    )


# -------------------------------------------------
# API - test
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


# -------------------------------------------------
# Start lokalny
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
