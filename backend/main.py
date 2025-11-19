from flask import Flask, request, jsonify, render_template, flash
import os
import requests
import easyocr

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev_secret_key")

# -------------------------------------------------
# OCR – EasyOCR
# -------------------------------------------------
reader = easyocr.Reader(['en'])  # model angielski – wystarczy do tablic

def run_ocr(image_bytes):
    temp_path = "temp_upload.jpg"
    with open(temp_path, "wb") as f:
        f.write(image_bytes)

    try:
        result = reader.readtext(temp_path, detail=0)  # detail=0 → czysty tekst
    except Exception as e:
        print("EasyOCR failed:", e)
        return None

    if not result:
        return None

    # Bierzemy pierwszy ciąg tekstowy z listy
    text = result[0]

    # czyszczymy
    clean = text.replace(" ", "").strip().upper()
    return clean


# -------------------------------------------------
# Supabase
# -------------------------------------------------
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"

def lookup_vehicle(plate):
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
        resp = requests.get(url, headers=headers, params=params)
    except:
        return None

    if resp.status_code not in (200, 206):
        print("Supabase error:", resp.text)
        return None

    rows = resp.json()
    if not rows:
        return None

    return rows[0]


# -------------------------------------------------
# Flask HTML
# -------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def index():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        if "file" not in request.files:
            flash("Nie przesłano pliku.", "error")
            return render_template("index.html")

        img = request.files["file"].read()

        plate = run_ocr(img)
        if not plate:
            flash("Nie udało się odczytać numeru rejestracyjnego.", "error")
            return render_template("index.html")

        registration_number = plate
        vehicle_data = lookup_vehicle(plate)

        if not vehicle_data:
            flash(f"Nie znaleziono danych pojazdu o numerze {plate}.", "warning")

    return render_template("index.html",
                           registration_number=registration_number,
                           vehicle_data=vehicle_data)


# -------------------------------------------------
# API Test
# -------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
