from flask import Flask, request, jsonify, render_template, flash
import os
import re
import psycopg
import requests

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "secret123")

# ==========================
# KONFIGURACJA
# ==========================
DATABASE_URL = os.environ.get("DATABASE_URL")
OCR_API_KEY = os.environ.get("OCR_API_KEY")

print("=== DEBUG: DATABASE_URL loaded ===")
print(DATABASE_URL)
print("====================================")

# ==========================
# Regex do tablic
# ==========================
def extract_polish_plate(full_text: str) -> str | None:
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

    match = re.search(classic_pattern, full_text)
    if match:
        return match.group(0).replace(" ", "")
    return None

# ==========================
# OCR.SPACE
# ==========================
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        print("OCR KEY missing!")
        return None

    try:
        resp = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("tablica.jpg", image_bytes)},
            data={
                "apikey": OCR_API_KEY,
                "language": "pol",
                "scale": True,
                "OCREngine": 2,
            },
            timeout=40,
        )

        result = resp.json()
        raw = result["ParsedResults"][0]["ParsedText"]

        plate = extract_polish_plate(raw)
        print("OCR extracted plate:", plate)

        return plate

    except Exception as e:
        print("OCR ERROR:", e)
        return None

# ==========================
# POŁĄCZENIE Z NEONDB
# ==========================
def lookup_vehicle(plate: str):
    if not DATABASE_URL:
        print("Brak DATABASE_URL")
        return None

    try:
        print("Connecting to DB...")
        with psycopg.connect(DATABASE_URL, sslmode="require") as conn:
            with conn.cursor() as cur:
                print("Connected. Running query...")

                cur.execute("""
                    SELECT *
                    FROM pojazdy
                    WHERE REPLACE(UPPER(numer_rejestracyjny), ' ', '') = %s
                """, (plate,))

                row = cur.fetchone()
                print("DB returned:", row)

                if not row:
                    return None

                columns = [desc[0] for desc in cur.description]
                row_dict = dict(zip(columns, row))

                # MAPPING do kluczy używanych w HTML
                return {
                    "Imie_wlasciciela": row_dict.get("imie_wlasciciela"),
                    "Nazwisko_wlasciciela": row_dict.get("nazwisko_wlasciciela"),
                    "Czy_Pojazd_Jest_Ubezpieczony": row_dict.get("czy_pojazd_jest_ubezpieczony"),
                    "Nazwa_Ubezpieczyciela": row_dict.get("nazwa_ubezpieczyciela"),
                    "Numer_Polis": row_dict.get("numer_polisy"),

                    "Marka": row_dict.get("marka"),
                    "Model": row_dict.get("model"),
                    "VIN": row_dict.get("vin"),
                    "Rok_produkcji": row_dict.get("rok_produkcji"),
                    "Rodzaj_paliwa": row_dict.get("rodzaj_paliwa"),
                    "Norma_euro": row_dict.get("norma_euro"),
                }

    except Exception as e:
        print("DB ERROR:", str(e))
        return None

# ==========================
# STRONA GŁÓWNA
# ==========================
@app.route("/", methods=["GET", "POST"])
def index():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        file = request.files.get("file")
        if not file:
            flash("Nie wybrano pliku.", "error")
            return render_template("index.html")

        plate = run_ocr(file.read())

        if not plate:
            flash("Nie udało się odczytać tablicy.", "error")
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

# ==========================
# API
# ==========================
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})

# ==========================
# RUN (LOCAL)
# ==========================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"Starting server on port {port}")
    app.run(host="0.0.0.0", port=port)
