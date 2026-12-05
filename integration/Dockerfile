FROM python:3.12-slim AS runtime
WORKDIR /app
RUN pip install --no-cache-dir mcp==1.26.0 httpx==0.28.1 beautifulsoup4==4.13.4 brotli==1.1.0
COPY --chmod=0644 server_v2.py test_v2.py cart_snapshot.py account_browser.py cart_reader.py test_cart_reader.py /app/
USER 65534:65534
CMD ["python", "/app/server_v2.py"]
FROM runtime AS browser
USER root
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-liberation ca-certificates && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir playwright==1.52.0
ENV CHROMIUM_PATH=/usr/bin/chromium
ENV HOME=/tmp
USER 65534:65534

FROM mcr.microsoft.com/playwright/python:v1.52.0-noble AS live-browser
WORKDIR /app
RUN pip install --no-cache-dir mcp==1.26.0 httpx==0.28.1 beautifulsoup4==4.13.4 brotli==1.1.0 playwright==1.52.0
COPY --chmod=0644 server_v2.py test_v2.py cart_snapshot.py account_browser.py cart_reader.py test_cart_reader.py /app/
ENV HOME=/tmp
USER 65534:65534
CMD ["python", "/app/server_v2.py"]
