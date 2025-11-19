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

print("=== DEBUG DATABASE_URL ===")
print(DATABASE_URL)
print("==========================")

# ==========================
# Regex do tablic
# ==========================
def extract_polish_plate(full_text: str) -> str | None:
    if not full_text:
        return None

    full_text = full_text.upper()

    pattern = r"\b([A-Z]{2,3}\s?[A-Z0-9]{4,5})\b"
    match = re.search(pattern, full_text)
    if match:
        return match.group(1).replace(" ", "")

    return None


# ==========================
# OCR.SPACE
# ==========================
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        print("Brak OCR_API_KEY!")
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
        print("OCR extracted:", plate)
        return plate

    except Exception as e:
        print("OCR error:", e)
        return None


# ==========================
# ZAPYTANIE DO NEONDB
# ==========================
def lookup_vehicle(plate: str):
    if not DATABASE_URL:
        print("Brak DATABASE_URL !!!")
        return None

    try:
        with psycopg.connect(
            DATABASE_URL,
            autocommit=True,  # Neon wymaga
            sslmode="require"  # Neon wymaga SSL
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM pojazdy
                    WHERE REPLACE(UPPER(numer_rejestracyjny), ' ', '') = %s
                    """,
                    (plate,),
                )

                row = cur.fetchone()
                if not row:
                    print("Brak rekordu w DB dla:", plate)
                    return None

                columns = [desc[0] for desc in cur.description]
                return dict(zip(columns, row))

    except Exception as e:
        print("DB error:", e)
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
            flash("Brak pliku.", "error")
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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
