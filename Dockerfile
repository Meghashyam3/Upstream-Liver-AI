FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS runtime
ENV PATH="/opt/venv/bin:$PATH"
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates python3-venv libgomp1 \
    && python3 -m venv /opt/venv && rm -rf /var/lib/apt/lists/*

# Pillow 13.0.0 has no published fix for CVE-2026-137940. Both targets
# omit its unused ImageMath native module in the installation layer.
FROM runtime AS frontend
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
COPY requirements.frontend.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.frontend.lock && pip check \
    && rm /opt/venv/lib/python3.12/site-packages/PIL/_imagingmath*.so && python -c "from PIL import Image; import importlib.util; assert importlib.util.find_spec('PIL._imagingmath') is None"
COPY app/main.py app/imaging.py app/
COPY src/medical_io.py src/medical_io.py
COPY .streamlit .streamlit
USER 10001:10001

FROM runtime AS backend
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp MPLCONFIGDIR=/tmp/matplotlib
ARG PYTORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
COPY requirements.backend.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install --index-url "$PYTORCH_INDEX_URL" torch==2.15.0 && grep -v '^torch==' requirements.backend.lock > /tmp/backend.txt && pip install -r /tmp/backend.txt && pip check \
    && rm /opt/venv/lib/python3.12/site-packages/PIL/_imagingmath*.so && python -c "from PIL import Image; import importlib.util; assert importlib.util.find_spec('PIL._imagingmath') is None"
COPY web/out web/out
COPY app app
COPY src src
USER 10001:10001
