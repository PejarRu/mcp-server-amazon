FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir mcp==1.26.0 httpx==0.28.1 beautifulsoup4==4.13.4 brotli==1.1.0
COPY server_v2.py test_v2.py /app/
USER 65534:65534
CMD ["python", "/app/server_v2.py"]
