FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home app \
 && mkdir -p /data /config \
 && chown app:app /data
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY budget_sms ./budget_sms
COPY categories.example.json /config/categories.json
USER 10001
EXPOSE 8080
CMD ["uvicorn", "budget_sms.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
