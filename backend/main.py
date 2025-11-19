from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# -------------------------------------------------
# KONFIGURACJA API
# -------------------------------------------------
OCR_API_KEY = os.environ.get("OCR_API_KEY")      # K82864339488957 na Render
SUPABASE_URL = os.environ.get("SUPABASE_URL")    # np. https://xxxxx.supabase.co
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")    # anon public key
SUPABASE_TABLE = "Pojazdy"


# -------------------------------------------------
# OCR – OCR.SPACE + REGEX na POLSKIE TABLICE
# -------------------------------------------------
def run_ocr(image_bytes):
    """Wyślij obraz do OCR.space, wyciągnij z tekstu numer tablicy wg wzorców PL."""
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    try:
        resp = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "pol",   # i tak są litery łacińskie
                "scale": True,
                "OCREngine": 2
            },
            timeout=40,
        )
    except Exception as e:
        print("Błąd połączenia z OCR.space:", e)
        return None

    try:
        result = resp.json()
    except Exception as e:
        print("Zły JSON z OCR.space:", e)
        return None

    try:
        raw_text = result["ParsedResults"][0]["ParsedText"]
    except Exception as e:
        print("Brak ParsedText w odpowiedzi OCR:", e, result)
        return None

    # Normalizacja tekstu – tylko A-Z/0-9/spacja, wielkie litery
    text = re.sub(r"[^A-Z0-9\s]", " ", raw_text.upper())
    print("OCR RAW:", repr(raw_text))
    print("OCR NORMALIZED:", repr(text))

    # ====== WZORCE TABLIC (jak w Twoim starym kodzie) ======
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

    motorcycle_pattern = (
        r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|"
        r"[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"
    )

    individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"

    short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"

    combined_pattern = (
        r"(" + classic_pattern + "|" + short_pattern + "|" +
        motorcycle_pattern + "|" + individual_pattern + r")"
    )

    match = re.search(combined_pattern, text)
    if match:
        plate = match.group(0).replace(" ", "")
        print("PLATE (regex):", plate)
        return plate

    # Fallback – wszystko bez spacji/enterów (gdy regex nie złapie)
    clean = text.replace(" ", "").replace("\n", "").strip()
    clean = re.sub(r"[^A-Z0-9]", "", clean)
    print("PLATE (fallback):", clean)
    return clean or None


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):
    """Pobierz dane pojazdu o podanym numerze z Supabase."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase (SUPABASE_URL / SUPABASE_KEY)")
        return None

    url = f"{SUPABASE_URL}/rest/v1/{SUPABASE_TABLE}"

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    # KLUCZOWE: select='*' – inaczej mogą wracać puste wyniki
    params = {
        "Numer_rejestracyjny": f"eq.{plate}",
        "select": "*",
        "limit": 1,
    }

    print("SUPABASE REQUEST:", url, params)

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
        print("SUPABASE STATUS:", resp.status_code)
        print("SUPABASE RAW:", resp.text[:500])
    except Exception as e:
        print("Błąd połączenia z Supabase:", e)
        return None

    if resp.status_code not in (200, 206):
        print("Supabase HTTP error:", resp.status_code, resp.text)
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Niepoprawny JSON z Supabase:", e, resp.text)
        return None

    if not rows:
        print("Supabase: brak wierszy dla", plate)
        return None

    print("Supabase row:", rows[0])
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
# RUN (lokalnie / na Renderze)
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
