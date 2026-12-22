FROM python:3.12-slim
# `import cadquery` loads OCP and all of VTK (including its OpenGL/UI rendering modules), which
# link X11/GL client libraries even though FORGE never opens a window. This is the set
# CadQuery's own container images install. gmsh (FEA, generative design) links the same X11/GL
# set plus the OpenMP runtime, libgomp1, which the slim image lacks: without it `import gmsh`
# fails and FEA reports itself unavailable (found by the CI Docker job, 2026-11-12).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libegl1 libglu1-mesa libglib2.0-0 libx11-6 libxext6 libxrender1 libxcursor1 \
        libxft2 libxinerama1 libxfixes3 libxi6 libsm6 libice6 libfontconfig1 libfreetype6 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY forge ./forge
# Fail the image build (not the first request) if a shared library is missing, and prove the
# kernel can build and mesh a part.
RUN FORGE_DB=/tmp/smoke.db python -c "import forge.api; from forge.engine import build_design; \
from forge.spec import default_spec; b = build_design(default_spec('wheel')); \
print('smoke ok', round(b['analysis']['totals']['volume_mm3'], 1))" && rm -f /tmp/smoke.db
# On x86-64, FEA and generative design must be available: import their libraries directly so a
# missing system library fails the build with its own error message. (On arm64 gmsh and pyamg
# have no wheels and FEA is documented as unavailable, so the check is skipped there.)
RUN python -c "import platform; x86 = platform.machine() in ('x86_64', 'AMD64'); \
import importlib; [importlib.import_module(m) for m in (('gmsh', 'skfem', 'pyamg', 'skimage.measure') if x86 else ())]; \
from forge import fea; from forge.topopt import pipeline; \
assert not x86 or (fea.available() and pipeline.available()), 'FEA/generative unavailable'; \
print('fea', fea.available(), 'generative', pipeline.available())"
# Run as an unprivileged user: code that gets control of the server process can't change the
# installed code or the system. Only /data (the database, generative results) is writable.
RUN useradd --create-home --uid 10001 forge && mkdir -p /data && chown forge:forge /data
USER forge
ENV FORGE_DB=/data/forge.db PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
# Unhealthy when the API does not answer or reports a broken worker pool, database or full storage.
HEALTHCHECK --interval=30s --timeout=25s --start-period=90s CMD ["python", "-m", "forge.healthcheck"]
CMD ["python", "-m", "uvicorn", "forge.api:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "10"]
