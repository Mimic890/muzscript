# muz: music library maintenance tool.
# Build:  docker compose -f docker-compose.build.yml build
# Run:    docker compose -f docker-compose.build.yml run --rm muz            (dashboard)
#         docker compose -f docker-compose.build.yml run --rm muz --dupes    (any muz arguments)
# The published image: ghcr.io/mimic890/muzscript (see docker-compose.yml).

FROM python:3.14-slim

# ffmpeg: --convert.  libchromaprint-tools (fpcalc): --dupes --acoustic.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MUZ_LIBRARY=/music \
    # The container runs as the host user (see docker-compose.yml), which has no home here.
    HOME=/tmp \
    # 256 colours and true colour for the TUI.
    TERM=xterm-256color \
    COLORTERM=truecolor

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# Set MORNYE=0 to build a smaller image without Mornye (--fetch then uses the
# built-in Deezer + LRCLIB client only). Mornye pulls its own GUI/web stack, so
# the difference is a few hundred megabytes.
ARG MORNYE=1
RUN if [ "$MORNYE" = "1" ]; then pip install ".[mornye]"; else pip install .; fi \
    && rm -rf /app/src /app/build

WORKDIR /music
ENTRYPOINT ["muz"]
