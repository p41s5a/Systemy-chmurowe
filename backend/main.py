from flask import Flask, request, jsonify
import requests
import base64
import os

app = Flask(__name__)

# === CONFIG ===
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
SUPABASE_TABLE = "Pojazdy"

HUGGINGFACE_OCR_URL = "https://api-inference.huggingface.co/models/microsoft/trocr-base-printed"
HUGGINGFACE_TOKEN = os.environ.get("HUGGINGFACE_TOKEN")

# -----------------------------------------------
# OCR – wysyłamy obraz do HuggingFace
# -----------------------------------------------
def run_ocr(image_bytes):
    headers = {"Authorization": f"Bearer {HUGGINGFACE_TOKEN}"}
    response = requests.post(
        HUGGINGFACE_OCR_URL,
        headers=headers,
        data=image_bytes
    )
    try:
        text = response.json()[0]["generated_text"]
        return text.strip().replace(" ", "")
    except Exception:
        return None

# -----------------------------------------------
# Zapytanie do Supabase
# -----------------------------------------------
def lookup_vehicle(plate):
    url = f"{SUPABASE_URL}/rest/v1/{SUPABASE_TABLE}?Numer_rejestracyjny=eq.{plate}"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}"
    }
    response = requests.get(url, headers=headers)
    try:
        data = response.json()
        if len(data) == 0:
            return None
        return data[0]
    except:
        return None

# -----------------------------------------------
# Endpoint 1 – OCR
# -----------------------------------------------
@app.route("/ocr", methods=["POST"])
def ocr():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400

    img = request.files["file"].read()
    plate = run_ocr(img)

    if not plate:
        return jsonify({"error": "ocr_failed"}), 500

    return jsonify({"plate": plate})

# -----------------------------------------------
# Endpoint 2 – Lookup pojazdu
# -----------------------------------------------
@app.route("/lookup/<plate>", methods=["GET"])
def lookup(plate):
    data = lookup_vehicle(plate)
    if not data:
        return jsonify({"error": "not_found"}), 404
    return jsonify(data)

# -----------------------------------------------
# Endpoint 3 – OCR + Lookup
# -----------------------------------------------
@app.route("/process", methods=["POST"])
def process():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400

    img = request.files["file"].read()
    plate = run_ocr(img)

    if not plate:
        return jsonify({"error": "ocr_failed"}), 500

    data = lookup_vehicle(plate)

    return jsonify({
        "plate": plate,
        "vehicle": data or "not_found"
    })


@app.route("/", methods=["GET"])
def root():
    return jsonify({"status": "ok", "message": "API działa"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
