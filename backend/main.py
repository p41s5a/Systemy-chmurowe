from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")  # klucz OCR.space: K82864339488957 w Render
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"

# -------------------------------------------------
# REGEXY POLSKICH TABLIC – z Twojego skryptu Vision API
# -------------------------------------------------

# klasyczne tablice samochodowe
classic_pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"

# krótkie formaty (np. stare, przyczepy itp.)
short_patterns = [
    r"[A-Z]\s?\d{3}",             # X 123
    r"[A-Z]\s?\d{2}[A-Z]",        # X 12A
    r"[A-Z]\s?[1-9][A-Z][1-9]",   # X 1A2
    r"[A-Z]\s?[A-Z]\d{2}",        # X A12
    r"[A-Z]\s?[1-9][A-Z]{2}",     # X 1AC
    r"[A-Z]\s?[A-Z]{2}[1-9]",     # X AC1
    r"[A-Z]\s?[A-Z][1-9][A-Z]",   # X A1C
]
short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"

# motocykle
motorcycle_pattern = (
    r"\b([A-Z]{2}\s?\d{4}|"
    r"[A-Z]{2}\s?\d{3}[A-Z]|"
    r"[A-Z]{2}\s?\d{2}[A-Z]\d{1}|"
    r"[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|"
    r"[A-Z]{2}\s?[A-Z]\d{3}|"
    r"[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"
)

# indywidualne – np. X 1234A, X 12345
individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"

# wszystko razem
combined_pattern = re.compile(
    "("
    + classic_pattern
    + "|"
    + short_pattern
    + "|"
    + motorcycle_pattern
    + "|"
    + individual_pattern
    + r")"
)

# -------------------------------------------------
# OCR – OCR.SPACE + WYBÓR TABLICY PO REGEXIE
# -------------------------------------------------
def run_ocr(image_bytes):
    """
    1. Wysyła obraz do OCR.space
    2. Bierze pełny tekst
    3. Czyści go z syfu
    4. Szuka wzorca polskiej tablicy (combined_pattern)
    5. Zwraca sam numer, np. 'SK132XL' albo None
    """
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    try:
        response = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",  # tablice łacińskie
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
        return None

    try:
        text = result["ParsedResults"][0]["ParsedText"]
    except Exception:
        print("ParsedText nie znaleziony:", result)
        return None

    # ----- CZYSZCZENIE TEKSTU -----
    # duże litery, usunięcie enterów
    text = text.upper().replace("\r", " ").replace("\n", " ")
    # zostawiamy tylko litery, cyfry i spacje
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    # normalizacja spacji
    text = re.sub(r"\s+", " ", text).strip()

    print("OCR RAW:", text)

    # ----- WYSZUKIWANIE TABLICY -----
    match = combined_pattern.search(text)
    if not match:
        print("Nie znaleziono wzorca tablicy w tekście OCR.")
        return None

    plate = match.group(0).replace(" ", "")
    print("PLATE MATCHED:", plate)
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
        "Accept": "application/json",
    }

    params = {
        "Numer_rejestracyjny": f"eq.{plate}",
        "limit": 1,
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("Błąd Supabase:", e)
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Supabase JSON error:", e)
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
            flash("Nie udało się odczytać numeru rejestracyjnego z obrazu.", "error")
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
