import os
import re
import pymysql.cursors
from flask import Flask, request, jsonify
import pytesseract
from PIL import Image
import io
import traceback
import base64

# --- Konfiguracja Aplikacji Flask ---
app = Flask(__name__)

# --- Konfiguracja Połączenia z Bazą Danych (z zmiennych środowiskowych) ---
# Te wartości są wczytywane z pliku .env
DB_HOST = os.environ.get("DB_HOST")
DB_USER = os.environ.get("DB_USER")
DB_PASSWORD = os.environ.get("DB_PASSWORD")
DB_NAME = os.environ.get("DB_NAME")
DB_PORT = int(os.environ.get("DB_PORT", 3306))

def get_db_connection():
    """Pomocnicza funkcja do tworzenia połączenia z PolarDB (MySQL)"""
    # Używamy connect_timeout=60, aby dać radę połączeniu Singapur-Frankfurt
    conn = pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        port=DB_PORT,
        connect_timeout=60, 
        cursorclass=pymysql.cursors.DictCursor
    )
    return conn

def detect_plate_with_tesseract(image_file_storage):
    """Funkcja wywołująca Tesseract OCR i zwracająca wykryty tekst"""
    try:
        # Wczytujemy cały strumień pliku do pamięci, aby ustabilizować odczyt
        image_data = image_file_storage.read()
        image_stream = io.BytesIO(image_data)
        image = Image.open(image_stream)
        
        # Używamy pytesseract do odczytania tekstu z obrazu
        full_text = pytesseract.image_to_string(image, lang='pol+eng')
        
        if not full_text:
            return None
        return full_text
        
    except Exception as e:
        # Błąd na tym etapie oznacza problem z instalacją Tesseracta
        print(f"Błąd Tesseract OCR: {e}")
        return None

@app.route("/analyze", methods=["POST"])
def analyze():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Brak pliku z obrazem"}), 400

    # 1. Wywołanie Tesseract OCR
    try:
        full_text = detect_plate_with_tesseract(file)
        if not full_text:
            return jsonify({"error": "Nie wykryto żadnego tekstu"}), 400
    
        # 2. Parsowanie numeru (Regex)
        classic_pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5}|[A-Z]{2,3}\s?[1-9][A-Z][0-9]{3}|[A-Z]{2,3}\s?[1-9][A-Z]{2}[0-9]{2})\b"
        short_patterns = [
            r"[A-Z]\s?\d{3}", r"[A-Z]\s?\d{2}[A-Z]", r"[A-Z]\s?[1-9][A-Z][1-9]",
            r"[A-Z]\s?[A-Z]\d{2}", r"[A-Z]\s?[1-9][A-Z]{2}", r"[A-Z]\s?[A-Z]{2}[1-9]",
            r"[A-Z]\s?[A-Z][1-9][A-Z]",
        ]
        motorcycle_pattern = r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"
        individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"
        short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"
        combined_pattern = r"(" + classic_pattern + "|" + short_pattern + "|" + motorcycle_pattern + "|" + individual_pattern + r")"
        
        match = re.search(combined_pattern, full_text.upper().replace("\n", " "))
        if not match:
            return jsonify({"error": "Nie znaleziono numeru rejestracyjnego w rozpoznanym tekście"}), 404

        registration_number = match.group(0).replace(" ", "").upper()

        # 3. Zapytanie do bazy PolarDB (MySQL)
        conn = get_db_connection()
        with conn.cursor() as cur:
            query = """
                SELECT * FROM Pojazdy
                WHERE REPLACE(UPPER(Numer_rejestracyjnego), ' ', '') = %s
                LIMIT 1
            """
            cur.execute(query, (registration_number,))
            vehicle_data = cur.fetchone()
            
        conn.close()
        
        # 4. Zwrócenie wyniku
        if not vehicle_data:
            return jsonify({"registration_number": registration_number, "vehicle_data": None})

        return jsonify({
            "registration_number": registration_number,
            "vehicle_data": vehicle_data
        })

    except Exception as e:
        # Ten kod wychwyci błędy sieciowe (np. zły host, złe hasło)
        traceback.print_exc()
        return jsonify({"error": f"FATALNY BŁĄD DB/OCR: {e}"}), 500

# --- Uruchomienie Serwera ---
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)