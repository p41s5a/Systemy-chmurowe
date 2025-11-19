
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

HUGGINGFACE_OCR_URL = HUGGINGFACE_OCR_URL = "https://api-inference.huggingface.co/models/microsoft/trocr-small-printed"
HUGGINGFACE_TOKEN = os.environ.get("HUGGINGFACE_TOKEN")


# -------------------------------------------------
# Funkcja: OCR na HuggingFace
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    """Wysyła obraz do modelu OCR na HuggingFace i zwraca odczytany tekst (numer rejestracyjny)."""
    if not HUGGINGFACE_TOKEN:
        print("Brak HUGGINGFACE_TOKEN w zmiennych środowiskowych")
        return None

    headers = {
        "Authorization": f"Bearer {HUGGINGFACE_TOKEN}",
    }

    try:
        resp = requests.post(
            HUGGINGFACE_OCR_URL,
            headers=headers,
            data=image_bytes,
            timeout=60,
        )
    except Exception as e:
        print("Błąd połączenia z HuggingFace:", e)
        return None

    if resp.status_code != 200:
        print("Błąd HF:", resp.status_code, resp.text[:200])
        return None
print("HF RAW RESPONSE:", resp.text)
    try:
        data = resp.json()
    except Exception as e:
        print("Niepoprawny JSON z HF:", e)
        return None

    # Oczekiwany format: lista z obiektem zawierającym "generated_text"
    try:
        if isinstance(data, list) and data:
            text = data[0].get("generated_text", "")
        elif isinstance(data, dict):
            text = data.get("generated_text", "")
        else:
            text = ""
    except Exception as e:
        print("Błąd parsowania odpowiedzi HF:", e)
        return None

    text = (text or "").strip()
    # usuwamy spacje, bo na tablicach ich nie ma
    text = text.replace(" ", "")
    return text or None


# -------------------------------------------------
# Funkcja: Zapytanie do Supabase po dane pojazdu
# -------------------------------------------------
def lookup_vehicle(plate: str):
    """Pobiera dane pojazdu o podanym numerze rejestracyjnym z Supabase."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak SUPABASE_URL lub SUPABASE_KEY w zmiennych środowiskowych")
        return None

    # endpoint REST Data API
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
        print("Błąd połączenia z Supabase:", e)
        return None

    if resp.status_code not in (200, 206):
        print("Błąd Supabase:", resp.status_code, resp.text[:200])
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Niepoprawny JSON z Supabase:", e)
        return None

    if not rows:
        return None

    # zwracamy pierwszy wiersz jako dict
    return rows[0]


# -------------------------------------------------
# Widok główny – formularz + wynik (HTML)
# -------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def index():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        if "file" not in request.files:
            flash("Nie przesłano pliku ze zdjęciem.", "error")
            return render_template("index.html")

        file = request.files["file"]
        if not file.filename:
            flash("Nie wybrano pliku.", "error")
            return render_template("index.html")

        image_bytes = file.read()
        if not image_bytes:
            flash("Przesłany plik jest pusty.", "error")
            return render_template("index.html")

        # OCR
        plate = run_ocr(image_bytes)
        if not plate:
            flash("Nie udało się odczytać numeru rejestracyjnego z obrazu.", "error")
            return render_template("index.html")

        # Supabase lookup
        data = lookup_vehicle(plate)
        registration_number = plate
        vehicle_data = data

        if not data:
            # brak danych – tylko numer rejestracyjny
            flash(f"Nie znaleziono danych pojazdu o numerze {plate}.", "warning")

    return render_template(
        "index.html",
        registration_number=registration_number,
        vehicle_data=vehicle_data,
    )


# -------------------------------------------------
# JSON API – do ewentualnych testów / integracji
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "message": "API działa"})


@app.route("/api/process", methods=["POST"])
def api_process():
    if "file" not in request.files:
        return jsonify({"error": "no_file"}), 400

    file = request.files["file"]
    image_bytes = file.read()
    if not image_bytes:
        return jsonify({"error": "empty_file"}), 400

    plate = run_ocr(image_bytes)
    if not plate:
        return jsonify({"error": "ocr_failed"}), 500

    data = lookup_vehicle(plate)
    return jsonify({"plate": plate, "vehicle": data or None})


# -------------------------------------------------
# Uruchomienie lokalne
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
