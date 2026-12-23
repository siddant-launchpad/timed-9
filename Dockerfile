# The base has Python and the packages in requirements.txt, and every service shares it. Pip adds only what you add
FROM ghcr.io/siddant-launchpad/python-base@sha256:32f011ac15ba8be8beca10ffb66bba9b7564a8afa4c0eac71443dc8469550c29
ENV PROMETHEUS_DISABLE_CREATED_SERIES=true
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
