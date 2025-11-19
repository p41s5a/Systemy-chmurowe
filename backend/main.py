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

print("============ DEBUG START ============")
print("DATABASE_URL =", DATABASE_URL)
print("OCR_API_KEY loaded =", bool(OCR_API_KEY))
print("======================================")


# ==========================
# Regex do tablic
# ==========================
def extract_polish_plate(full_text: str) -> str | None:
    print("RAW OCR TEXT:", repr(full_text))

    if not full_text:
        print("FULL_TEXT is empty - can't extract plate")
        return None

    full_text = full_text.upper()

    # podstawowy wzorzec
    classic_pattern = (
        r"\b("
        r"[A-Z]{2,3}\s?\d[A-Z0-9]{4,5}"
        r"|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}"
        r"|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2}"
        r")\b"
    )

    match = re.search(classic_pattern, full_text)
    print("Regex match:", match)

    if match:
        plate = match.group(0).replace(" ", "")
        print("FINAL EXTRACTED PLATE:", plate)
        return plate

    print("NO PLATE FOUND in OCR text!")
    return None


# ==========================
# OCR.SPACE
# ==========================
def run_ocr(image_bytes: bytes) -> str | None:
    if not OCR_API_KEY:
        print("ERROR: OCR_API_KEY missing!")
        return None

    print("Sending image to OCR.space...")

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

        print("OCR STATUS:", resp.status_code)
        result = resp.json()
        print("OCR RAW RESULT:", result)

        raw_text = result["ParsedResults"][0]["ParsedText"]
        return extract_polish_plate(raw_text)

    except Exception as e:
        print("OCR ERROR:", e)
        return None


# ==========================
# POŁĄCZENIE Z NEONDB
# ==========================
def lookup_vehicle(plate: str):
    print("LOOKUP VEHICLE CALLED with:", plate)

    if not DATABASE_URL:
        print("FATAL: DATABASE_URL is EMPTY!")
        return None

    try:
        print("Connecting to Neon...")
        conn = psycopg.connect(DATABASE_URL)
        print("DB CONNECTED SUCCESSFULLY")

        cur = conn.cursor()

        print("Executing SQL query for plate:", plate)

        cur.execute("""
            SELECT *
            FROM pojazdy
            WHERE REPLACE(UPPER(numer_rejestracyjny), ' ', '') = %s
        """, (plate,))

        row = cur.fetchone()
        print("SQL RESULT:", row)

        if not row:
            print("NO VEHICLE FOUND in database.")
            return None

        columns = [desc[0] for desc in cur.description]
        return dict(zip(columns, row))

    except Exception as e:
        print("DB ERROR:", e)
        return None


# ==========================
# STRONA GŁÓWNA
# ==========================
@app.route("/", methods=["GET", "POST"])
def index():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        print("===== NEW REQUEST =====")

        file = request.files.get("file")
        if not file:
            flash("Brak pliku.", "error")
            print("No file uploaded!")
            return render_template("index.html")

        print("Running OCR...")
        plate = run_ocr(file.read())
        print("OCR RESULT PLATE =", plate)

        if not plate:
            flash("Nie udało się odczytać tablicy.", "error")
            return render_template("index.html")

        registration_number = plate

        print("Querying database with plate =", plate)
        vehicle_data = lookup_vehicle(plate)

        print("FINAL VEHICLE DATA:", vehicle_data)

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
