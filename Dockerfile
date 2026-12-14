FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.licenses="Apache-2.0"

RUN apt-get update \
    && apt-get install --no-install-recommends -y python3 python3-dbus python3-gi tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/echo-wall-clock

COPY pi_echo.py agt.py rfcomm.py LICENSE NOTICE ./

RUN mkdir -p /opt/echo-wall-clock/logs \
    && python3 pi_echo.py --help > /dev/null

ENTRYPOINT ["python3", "/opt/echo-wall-clock/pi_echo.py"]
CMD ["--help"]
