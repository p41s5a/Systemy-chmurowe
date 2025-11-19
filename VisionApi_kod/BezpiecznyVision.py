# Importy
import requests
import base64
import re
import os
from google.cloud import bigquery
from dotenv import load_dotenv

load_dotenv(dotenv_path=r"C:\Vision\API\VisionAPIkey.env")

# === Ustawienia ===
image_path = r"C:\Vision\Tablica_s.jpg"
google_credentials_path = r"C:\Vision\API\rejestrsamochodow-7e691e1173d3.json"  

api_key = os.getenv("GOOGLE_VISION_API_KEY")
if not api_key:
    raise EnvironmentError("Brak klucza API! Upewnij się, że plik .env zawiera GOOGLE_VISION_API_KEY")

os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = google_credentials_path

project_id = "rejestrsamochodow"
dataset_id = "Pojazdy"
table_name = "Pojazdy"

# === Wczytanie i kodowanie obrazu ===
with open(image_path, "rb") as image_file:
    content = base64.b64encode(image_file.read()).decode("utf-8")

# === Zapytanie do Vision API ===
url = f"https://vision.googleapis.com/v1/images:annotate?key={api_key}"
payload = {
    "requests": [
        {
            "image": {"content": content},
            "features": [{"type": "TEXT_DETECTION"}],
        }
    ]
}

try:
    response = requests.post(url, json=payload)
    response.raise_for_status()
    result = response.json()
except Exception as e:
    print(f"Błąd przetwarzania obrazu: {e}")
    exit()

# === Parsowanie tekstu ===
if "textAnnotations" in result["responses"][0]:
    full_text = result["responses"][0]["textAnnotations"][0]["description"]

# Regexy dla klasycznych i krótkich tablic
# Regex dla klasycznych, krótkich tablic i motocykli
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

# Nowy regex do motocykli
motorcycle_pattern = r"\b([A-Z]{2}\s?\d{4}|[A-Z]{2}\s?\d{3}[A-Z]|[A-Z]{2}\s?\d{2}[A-Z]\d{1}|[A-Z]{2}\s?[1-9][A-Z]{2}\d{2}|[A-Z]{2}\s?[A-Z]\d{3}|[A-Z]{2}\s?[A-Z]{2}[A-Z0-9]{2})\b"

# Regex dla tablic indywidualnych
individual_pattern = r"\b([A-Z]\s?\d{3,5}[A-Z]{1,2})\b"  # Format: X 1234A, X 12345

# Łączenie wszystkich regexów
short_pattern = r"\b(" + "|".join(short_patterns) + r")\b"

# Tworzymy główny regex łącząc wszystkie formaty
combined_pattern = r"(" + classic_pattern + "|" + short_pattern + "|" + motorcycle_pattern + "|" + individual_pattern + r")"

# Próbujemy dopasować wzorzec do rozpoznanego tekstu
match = re.search(combined_pattern, full_text)

if match:
    registration_number = match.group(0).replace(" ", "")  # Usuwamy ewentualną spację
    print(f"Numer rejestracyjny: {registration_number}")

    # === Zapytanie do BigQuery ===
    try:
        client = bigquery.Client()
        query = f"""
            SELECT *
            FROM `{project_id}.{dataset_id}.{table_name}`
            WHERE REPLACE(UPPER(Numer_rejestracyjny), ' ', '') = '{registration_number}'
            LIMIT 1
        """
        query_job = client.query(query)
        result = query_job.result()

        # Wyświetlanie wyniku
        rows = list(result)
        if rows:
            row = rows[0]
            print("\nZnaleziono dane pojazdu:")
            print(f"  Właściciel: {row['Numer_rejestracyjny']}")
            print(f"  VIN: {row['VIN']}")
            print(f"  Marka: {row['Marka']}")
            print(f"  Model: {row['Model']}")
            print(f"  Rodzaj_paliwa: {row['Rodzaj_paliwa']}")
            print(f"  Norma_euro: {row['Norma_euro']}")
            print(f"  Rok_produkcji: {row['Rok_produkcji']}")
            print(f"  Imie_wlasciciela: {row['Imie_wlasciciela']}")
            print(f"  Nazwisko_wlasciciela: {row['Nazwisko_wlasciciela']}")
            print(f"  Numer_Polisy: {row['Numer_Polisy']}")
            print(f"  Czy_Pojazd_Jest_Ubezpieczony: {row['Czy_Pojazd_Jest_Ubezpieczony']}")
            print(f"  Nazwa_Ubezpieczyciela: {row['Nazwa_Ubezpieczyciela']}")
        else:
            print("Nie znaleziono danych dla tej tablicy w bazie BigQuery.")
    except Exception as e:
        print(f"Błąd zapytania do BigQuery: {e}")
else:
    print("Nie znaleziono numeru rejestracyjnego.")