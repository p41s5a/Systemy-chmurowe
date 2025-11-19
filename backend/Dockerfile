# Oficjalny obraz z Pythonem 3.11 – pełna wersja, bez ograniczeń jak slim
FROM python:3.11

# Katalog roboczy w kontenerze – tu trafia kod i wszystko się wykonuje
WORKDIR /app

# Cała zawartość katalogu projektu kopiowana do środka kontenera
COPY . .

# Instalacja zależności z pliku requirements.txt
RUN pip install -r requirements.txt

# Port 8080 – tylko przydatny lokalnie, Cloud Run i tak go nadpisze
EXPOSE 8080

# Start aplikacji – uruchomienie serwera Flask
CMD ["python", "main.py"]
