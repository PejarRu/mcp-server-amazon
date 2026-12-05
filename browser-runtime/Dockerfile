FROM mcr.microsoft.com/playwright/python:v1.52.0-noble
RUN pip install --no-cache-dir playwright==1.52.0
WORKDIR /app
COPY --chmod=0644 cart_reader.py test_cart_reader.py /app/
USER pwuser
CMD ["python","-m","unittest","-v","test_cart_reader"]
