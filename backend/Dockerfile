# ---------------------------
#  Dockerfile dla Flask + Render + NeonDB
# ---------------------------

FROM python:3.11-slim

# Ustawiamy katalog roboczy
WORKDIR /app

# Kopiujemy requirements
COPY requirements.txt .

# Instalujemy zależności (ważne: gunicorn!)
RUN pip install --no-cache-dir -r requirements.txt

# Kopiujemy resztę kodu
COPY . .

# Render przekazuje port w zmiennej środowiskowej $PORT
ENV PORT=10000

# Wystaw PORT dla informacji
EXPOSE 10000

# === KLUCZOWA ZMIANA ===
# Uruchamiamy aplikację produkcyjnie, a NIE python main.py
CMD ["gunicorn", "-w", "4", "-b", "0.0.0.0:${PORT}", "main:app"]
