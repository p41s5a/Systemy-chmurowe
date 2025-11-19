from flask import Flask, request, jsonify, render_template, flash
import requests
import os
import re
from io import BytesIO
from PIL import Image, ImageOps, ImageFilter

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
# PRE-PROCESSING OBRAZU DLA OCR – BEZ KADROWANIA
# -------------------------------------------------
def preprocess_image(image_bytes: bytes) -> bytes:
    """
    Obrabia CAŁE zdjęcie (bez przycinania):
    - ewentualnie powiększa (jeśli jest małe),
    - konwertuje do grayscale,
    - autokontrast + lekkie wyostrzenie.
    Zwraca bajty JPEG gotowe do wysłania do OCR.
    """
    try:
        img = Image.open(BytesIO(image_bytes))
    except Exception:
        # gdy coś pójdzie źle – użyj oryginału
        return image_bytes

    img = img.convert("RGB")
    w, h = img.size

    # Jeśli obraz jest niewielki – powiększamy, żeby OCR miał więcej pikseli
    long_side = max(w, h)
    target = 1000  # docelowy rozmiar dłuższego boku
    if long_side < target:
        scale = target / long_side
        new_w = int(w * scale)
        new_h = int(h * scale)
        img = img.resize((new_w, new_h), Image.LANCZOS)

    # grayscale + autokontrast + lekkie wyostrzenie
    img = img.convert("L")
    img = ImageOps.autocontrast(img)
    img = img.filter(ImageFilter.SHARPEN)

    buf = BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


# -------------------------------------------------
#  🔥 Inteligentne wyciąganie numeru tablicy
# -------------------------------------------------
def parse_plate(text: str) -> str | None:
    if not text:
        return None

    # normalizacja
    text = text.upper()
    text = text.replace("\n", " ")

    # 1) wszystkie kandydaty złożone z A-Z0-9 (długość 4-8)
    raw = re.sub(r"[^A-Z0-9]", " ", text)
    candidates = re.findall(r"[A-Z0-9]{4,8}", raw)

    # 2) dodatkowe wzorce (klasyczne i ogólne)
    classic_pattern = r"[A-Z]{2,3}\d[A-Z0-9]{4,5}"
    mixed_pattern = r"[A-Z]{1,3}[A-Z0-9]{3,6}"
    candidates += re.findall(classic_pattern, raw)
    candidates += re.findall(mixed_pattern, raw)

    if not candidates:
        return None

    best = None
    best_score = -1

    for cand in candidates:
        # musi zawierać przynajmniej 1 literę i 1 cyfrę
        if not (any(c.isalpha() for c in cand) and any(c.isdigit() for c in cand)):
            continue
        # zwykle tablica zaczyna się literą
        if not cand[0].isalpha():
            continue

        length = len(cand)
        score = 0

        # długość 6–7 (typowa tablica) – duży bonus
        if 6 <= length <= 7:
            score += 3
        elif 5 <= length <= 8:
            score += 2

        # długie ciągi samych cyfr kara
        if re.search(r"\d{4,}", cand):
            score -= 1

        score += length * 0.3  # lekki bonus za długość

        if score > best_score:
            best_score = score
            best = cand

    if best is None and candidates:
        best = max(candidates, key=len)

    return best


# -------------------------------------------------
# OCR – OCR.SPACE z pre-processingiem
# -------------------------------------------------
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY w zmiennych Render!")
        return None

    processed = preprocess_image(image_bytes)

    try:
        response = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", processed)},
            data={
                "apikey": OCR_API_KEY,
                "language": "eng",   # znaki łacińskie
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
        raw_text = result["ParsedResults"][0]["ParsedText"]
    except Exception:
        print("Błąd JSON OCR:", result if "result" in locals() else "brak")
        return None

    plate = parse_plate(raw_text)
    return plate


# -------------------------------------------------
# Zapytanie do Supabase
# -------------------------------------------------
def lookup_vehicle(plate: str):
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
