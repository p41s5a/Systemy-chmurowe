# Zaimportować niezbędne biblioteki
from flask import Flask, request, jsonify
import base64
import os
import re
import requests
from google.cloud import bigquery

# Zainicjalizować aplikację Flask
app = Flask(__name__)

# Ustawić zmienną środowiskową z poświadczeniami do Google Cloud
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = "rejestrsamochodow-7e691e1173d3.json"

# Utworzyć trasę API obsługującą POST na adresie /analyze
@app.route("/analyze", methods=["POST"])
def analyze():
    # Sprawdzić, czy przesłano plik z obrazem
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Brak pliku z obrazem"}), 400

    # Zakodować przesłany plik jako base64
    content = base64.b64encode(file.read()).decode("utf-8")

    # Pobrać klucz API do Google Vision z zmiennych środowiskowych
    api_key = os.environ.get("GOOGLE_VISION_API_KEY")
    if not api_key:
        return jsonify({"error": "Brak GOOGLE_VISION_API_KEY w środowisku"}), 500

    # Przygotować adres i payload do zapytania do Vision API
    vision_url = f"https://vision.googleapis.com/v1/images:annotate?key={api_key}"
    payload = {
        "requests": [{
            "image": {"content": content},
            "features": [{"type": "TEXT_DETECTION"}]
        }]
    }

    # Wysłać żądanie do Vision API i obsłużyć ewentualne błędy
    try:
        response = requests.post(vision_url, json=payload)
        response.raise_for_status()
        result = response.json()
    except requests.RequestException as e:
        return jsonify({"error": f"Błąd Vision API: {e}"}), 500

    # Wydobyć wykryty tekst z odpowiedzi
    try:
        full_text = result["responses"][0]["textAnnotations"][0]["description"]
    except (KeyError, IndexError):
        return jsonify({"error": "Nie wykryto żadnego tekstu"}), 400

    # Dopasować numer rejestracyjny za pomocą wyrażenia regularnego
    pattern = r"\b([A-Z]{2,3}\s?\d[A-Z0-9]{4,5})\b"
    match = re.search(pattern, full_text)
    if not match:
        return jsonify({"error": "Nie znaleziono numeru rejestracyjnego"}), 404

    # Wyczyścić i sformatować numer rejestracyjny
    registration_number = match.group(0).replace(" ", "").upper()

    # Wykonać zapytanie do BigQuery z użyciem wykrytego numeru
    try:
        client = bigquery.Client()
        query = f"""
    SELECT
      Imie_wlasciciela,
      Nazwisko_wlasciciela,
      Marka,
      Model,
      Rok_produkcji,
      Norma_euro,
      Rodzaj_paliwa,
      VIN,
      Czy_Pojazd_Jest_Ubezpieczony,
      Nazwa_Ubezpieczyciela,
      CAST(Numer_Polisy AS STRING) AS Numer_Polis,
      Numer_rejestracyjny
    FROM `rejestrsamochodow.Pojazdy.Pojazdy`
    WHERE REPLACE(UPPER(Numer_rejestracyjny), ' ', '') = '{registration_number}'
    LIMIT 1
"""
        result = list(client.query(query).result())
    except Exception as e:
        return jsonify({"error": f"Błąd BigQuery: {e}"}), 500

    # Sprawdzić, czy znaleziono dane pojazdu
    if not result:
        return jsonify({"registration_number": registration_number, "vehicle_data": None})

    # Przekonwertować wynik z BigQuery na słownik
    row = result[0]
    vehicle_data = dict(row)

    # Zwrócić numer rejestracyjny i dane pojazdu jako JSON
    return jsonify({
        "registration_number": registration_number,
        "vehicle_data": vehicle_data
    })

# Uruchomić serwer Flask lokalnie (gdy plik wykonywany bezpośrednio)
if __name__ == "__main__":
    import os
    # Pobrać numer portu z ENV lub domyślnie 8080, nasłuchiwać na wszystkich interfejsach
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
