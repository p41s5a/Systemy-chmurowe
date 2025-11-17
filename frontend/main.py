from flask import Flask, render_template, request, flash
import requests

# Inicjalizacja aplikacji Flask
app = Flask(__name__)
app.secret_key = "super-secret" 

# Adres Twojego backendu Dockera (poprawiony na 127.0.0.1)
API_URL = "http://127.0.0.1:8080/analyze"

# Główna strona – formularz przesyłania zdjęcia i wyniki
@app.route("/", methods=["GET", "POST"])
def upload():
    registration_number = None
    vehicle_data = None

    if request.method == "POST":
        file = request.files.get("file")
        if not file:
            flash("Nie wybrano pliku.")
        else:
            try:
                # Wyślij plik do backendu
                res = requests.post(API_URL, files={"file": file})
                if res.status_code == 200:
                    data = res.json()
                    registration_number = data.get("registration_number")
                    vehicle_data = data.get("vehicle_data")
                    if not vehicle_data:
                        flash("Nie znaleziono danych pojazdu.")
                else:
                    # Obsługa błędów z backendu (backend zawsze zwraca JSON)
                    flash(res.json().get("error", "Błąd analizy zdjęcia."))
            except Exception as e:
                flash(f"Błąd połączenia z backendem: {str(e)}") # To jest ten błąd "Expecting value"

    # Przekazanie danych do szablonu HTML
    return render_template("index.html",
                           registration_number=registration_number,
                           vehicle_data=vehicle_data)

# Uruchomienie lokalne (tylko przy testowaniu poza App Engine)
if __name__ == "__main__":
    app.run(debug=True)