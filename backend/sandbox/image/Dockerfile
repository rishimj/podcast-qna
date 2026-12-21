# Image for agent-written analysis code. No network at run time (see sandbox/runner.py), so
# everything the code may import is installed here, pinned.
FROM python:3.12.8-slim

RUN pip install --no-cache-dir pandas==2.2.3 pyarrow==18.1.0 numpy==2.2.1 \
    && useradd --uid 1000 --create-home --shell /usr/sbin/nologin sandbox

ENV MPLBACKEND=Agg PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 1000:1000
WORKDIR /workspace
