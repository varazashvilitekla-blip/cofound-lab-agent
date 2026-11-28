# Hugging Face Spaces (Docker SDK). Secrets: GROQ_API_KEY, SHEETS_WEBAPP_URL, SHEETS_SECRET, APP_SECRET
FROM python:3.11-slim
RUN useradd -m -u 1000 user
WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=user . .
USER user
EXPOSE 7860
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "7860"]
