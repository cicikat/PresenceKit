# PresenceKit sandbox image with a headless browser (PR-C).
#
# Default sandbox sessions still use python:3.12-slim; build this image and
# point PRESENCEKIT_SANDBOX_IMAGE at it to enable sandbox_render_screenshot /
# sandbox_inspect_image inside the sandbox worker.
FROM python:3.12-slim

# Playwright's --with-deps installs the Chromium system libraries; the two
# font packages keep Chinese text in screenshots from rendering as tofu.
RUN pip install --no-cache-dir playwright \
    && playwright install chromium --with-deps \
    && apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
