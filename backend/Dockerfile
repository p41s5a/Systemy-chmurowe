# Używamy pełnego obrazu Pythona 3.11
FROM python:3.11

# KROK 1: Instalacja Tesseract OCR
# Aktualizujemy system i instalujemy Tesseracta oraz wszystkie pakiety językowe
RUN apt-get update && \
    apt-get install -y tesseract-ocr-all

# KROK 2: Przygotowanie aplikacji
WORKDIR /app
COPY . .
RUN pip install -r requirements.txt

EXPOSE 8080
CMD ["python", "main.py"]