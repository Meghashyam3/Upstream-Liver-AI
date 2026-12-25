FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS frontend
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
COPY requirements.frontend.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.frontend.lock && pip check
COPY app/main.py app/imaging.py app/
COPY src/medical_io.py src/medical_io.py
COPY .streamlit .streamlit
USER 10001:10001

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS backend
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp MPLCONFIGDIR=/tmp/matplotlib
ARG PYTORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
COPY requirements.backend.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install --index-url "$PYTORCH_INDEX_URL" torch==2.15.0 && grep -v '^torch==' requirements.backend.lock > /tmp/backend.txt && pip install -r /tmp/backend.txt && pip check
COPY web/out web/out
COPY app app
COPY src src
USER 10001:10001
