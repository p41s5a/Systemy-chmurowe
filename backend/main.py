from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re
from io import BytesIO
from PIL import Image, ImageOps, ImageFilter  # Pillow

# -------------------------------------------------
# KONFIGURACJA APLIKACJI
# -------------------------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# Klucze / adresy – ustawione w Render -> Environment
OCR_API_KEY = os.environ.get("OCR_API_KEY")        # np. K82864339488957
SUPABASE_URL = os.environ.get("SUPABASE_URL")      # np. https://...supabase.co  (bez /rest/v1)
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")      # anon public key
SUPABASE_TABLE = "Pojazdy"


# -------------------------------------------------
# NORMALIZACJA / WZORCE TABLIC PL
# -------------------------------------------------
# Regexy wzięte z Twojego skryptu Google Vision
CLASSIC_PATTERN = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"

SHORT_PATTERNS = [
    r"[A-Z]\s?\d{3}",             # X 123
    r"[A-Z]\s?\d{2}[A-Z]",        # X 12A
    r"[A-Z]\s?[1-9][A-Z][1-9]",   # X 1A2
    r"[A-Z]\s?[A-Z]\d{2}",        # X A12
    r"[A-Z]\s?[1-9][A-Z]{2}",     # X 1AC
    r"[A-Z]\s?[A-Z]{2}[1-9]",     # X AC1
    r"[A-Z]\s?[A-Z][1-9][A-Z]",   # X A1C
]

MOTORCYCLE_PATTERN = r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"

INDIVIDUAL_PATTERN = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"  # X 1234A, X 12345

SHORT_PATTERN = r"\b(" + "|".join(SHORT_PATTERNS) + r")\b"

COMBINED_PATTERN = (
    r"(" + CLASSIC_PATTERN + "|" + SHORT_PATTERN + "|" + MOTORCYCLE_PATTERN + "|" + INDIVIDUAL_PATTERN + r")"
)


def normalize_plate(ocr_text: str) -> str | None:
    """
    Z OCR dostajemy jakiś tekst – tutaj wyciągamy z niego numer tablicy,
    używając dokładnie tych samych regexów co w Twoim skrypcie Vision API.
    """
    if not ocr_text:
        return None

    # Upraszczamy: tylko wielkie litery/cyfry/spacje
    cleaned = re.sub(r"[^A-Z0-9 \n]", " ", ocr_text.upper())
    cleaned = cleaned.replace("\n", " ")

    print("NORMALIZE_PLATE RAW TEXT:", repr(ocr_text))
    print("NORMALIZE_PLATE CLEANED :", repr(cleaned))

    match = re.search(COMBINED_PATTERN, cleaned)
    if not match:
        print("NORMALIZE_PLATE: brak dopasowania regex")
        return None

    plate = match.group(0).replace(" ", "")
    print("NORMALIZE_PLATE RESULT  :", plate)
    return plate


# -------------------------------------------------
# OCR – przygotowanie obrazu + OCR.space
# -------------------------------------------------
def preprocess_image(image_bytes: bytes) -> bytes:
    """
    Ulepsza obraz: skala szarości, automatyczny kontrast, wyostrzenie, powiększenie.
    NIE tniemy kadru – cały obraz.
    Zwracamy z powrotem bytes JPG, które wysyłamy do OCR.space.
    """
    try:
        img = Image.open(BytesIO(image_bytes)).convert("L")  # grayscale
    except Exception as e:
        print("preprocess_image: nie udało się otworzyć obrazu:", e)
        return image_bytes

    # lekkie powiększenie, żeby litery były czytelniejsze
    w, h = img.size
    scale = 1.5
    img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    # auto-kontrast + lekkie wyostrzenie
    img = ImageOps.autocontrast(img)
    img = img.filter(ImageFilter.SHARPEN)

    out = BytesIO()
    img.save(out, format="JPEG", quality=95)
    return out.getvalue()


def run_ocr(image_bytes: bytes) -> str | None:
    """
    Wywołanie OCR.space, potem wyciągnięcie numeru tablicy regexem.
    Zwraca gotowy numer tablicy albo None.
    """
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    processed_bytes = preprocess_image(image_bytes)

    try:
        response = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", processed_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",   # tablice łacińskie
                "scale": True,
                "OCREngine": 2
            },
            timeout=60
        )
    except Exception as e:
        print("Błąd połączenia z OCR.space:", e)
        return None

    try:
        result = response.json()
    except Exception as e:
        print("run_ocr: zły JSON OCR:", e)
        print("RAW RESPONSE:", response.text[:500])
        return None

    print("OCR RAW JSON (skrócone):", str(result)[:400])

    try:
        text = result["ParsedResults"][0]["ParsedText"]
    except Exception as e:
        print("run_ocr: ParsedText nie znaleziony:", e)
        print("FULL RESULT:", result)
        return None

    if not text:
        print("run_ocr: pusty tekst z OCR")
        return None

    return text


# -------------------------------------------------
# Supabase – pobranie danych pojazdu
# -------------------------------------------------
def lookup_vehicle(plate: str):
    """
    Szuka pojazdu w Supabase po Numer_rejestracyjny.
    Używa ilike.*TABLICA* żeby nie zgubić wariantów.
    """
    plate_norm = plate.strip().upper() if plate else None

    if not plate_norm:
        print("lookup_vehicle: pusty plate_norm")
        return None

    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Brak konfiguracji Supabase")
        return None

    base_url = SUPABASE_URL.rstrip("/")  # ważne: bez końcowego /
    url = f"{base_url}/rest/v1/{SUPABASE_TABLE}"

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept": "application/json",
    }

    # ilike zawiera – *SBE6859G*
    params = {
        "select": "*",
        "Numer_rejestracyjny": f"ilike.*{plate_norm}*",
        "limit": 1,
    }

    print("SUPABASE REQUEST URL   :", url)
    print("SUPABASE REQUEST PARAMS:", params)

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
    except Exception as e:
        print("Błąd Supabase (połączenie):", e)
        return None

    print("SUPABASE DEBUG STATUS  :", resp.status_code)
    print("SUPABASE DEBUG BODY    :", resp.text[:400])

    if resp.status_code not in (200, 206):
        return None

    try:
        rows = resp.json()
    except Exception as e:
        print("Błąd parsowania JSON z Supabase:", e)
        return None

    if not rows:
        print("SUPABASE: brak wierszy dla", plate_norm)
        return None

    print("SUPABASE: znaleziono rekord:", rows[0])
    return rows[0]


# -------------------------------------------------
# STRONA GŁÓWNA – HTML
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

        # 1) surowy tekst z OCR
        ocr_text = run_ocr(image_bytes)
        if not ocr_text:
            flash("Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        # 2) wyciągnięcie numeru PL tablicy
        plate = normalize_plate(ocr_text)
        if not plate:
            flash("Nie udało się dopasować numeru tablicy do polskiego formatu.", "error")
            return render_template("index.html")

        # 3) zapis do zmiennej do wyświetlenia
        registration_number = plate

        # 4) Supabase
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

    ocr_text = run_ocr(image_bytes)
    if not ocr_text:
        return jsonify({"error": "ocr_failed"}), 500

    plate = normalize_plate(ocr_text)
    if not plate:
        return jsonify({"error": "plate_not_matched"}), 422

    data = lookup_vehicle(plate)
    return jsonify({"plate": plate, "vehicle": data})


# -------------------------------------------------
# HEALTHCHECK
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


# -------------------------------------------------
# URUCHOMIENIE LOKALNE
# -------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
