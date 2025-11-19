from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")  # klucz OCR.space
SUPABASE_URL = os.environ.get("SUPABASE_URL")  # np. https://...supabase.co LUB z /rest/v1
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")  # anon public key
SUPABASE_TABLE = "Pojazdy"

# -------------------------------------------------
# REGEXY POLSKICH TABLIC – z Twojego skryptu Vision API
# -------------------------------------------------

# klasyczne tablice samochodowe
classic_pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"

# krótkie formaty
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

# indywidualne
individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"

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
    text = text.upper().replace("\r", " ").replace("\n", " ")
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    print("OCR RAW:", text, flush=True)

    # ----- WYSZUKIWANIE TABLICY -----
    match = combined_pattern.search(text)
    if not match:
        print("Nie znaleziono wzorca tablicy w tekście OCR.", flush=True)
        return None

    plate = match.group(0).replace(" ", "")
    print("PLATE MATCHED:", plate, flush=True)
    return plate or None


# -------------------------------------------------
# Supabase – pobranie danych pojazdu (POPRAWIONE)
# -------------------------------------------------
def lookup_vehicle(plate: str):
    """
    Szuka pojazdu w Supabase.
    Działa niezależnie czy SUPABASE_URL ma już /rest/v1 czy nie.
    Używa ilike.*TABLICA* żeby złapać np. ewentualne spacje.
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase")
        return None

    base = SUPABASE_URL.rstrip("/")

    # jeśli ktoś wpisał już /rest/v1 w zmiennej – nie dokładamy drugi raz
    if "/rest/v1" in base:
        url = f"{base}/{SUPABASE_TABLE}"
    else:
        url = f"{base}/rest/v1/{SUPABASE_TABLE}"

    plate_upper = plate.upper().strip()

    # szukamy „zawiera” – *SBE6859G* itp.
    params = {
        "select": "*",
        "Numer_rejestracyjny": f"ilike.*{plate_upper}*",
        "limit": 1,
    }

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    print("SUPABASE URL   :", url, flush=True)
    print("SUPABASE PARAMS:", params, flush=True)

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("Błąd Supabase (połączenie):", e, flush=True)
        return None

    print("SUPABASE STATUS:", resp.status_code, flush=True)
    print("SUPABASE BODY  :", resp.text[:400], flush=True)

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Supabase JSON error:", e, flush=True)
        return None

    if not rows:
        print("SUPABASE: brak wierszy dla", plate_upper, flush=True)
        return None

    print("SUPABASE: znaleziono rekord:", rows[0], flush=True)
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

        registration_number = plate
        vehicle_data = lookup_vehicle(plate)

        if not vehicle_data:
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
