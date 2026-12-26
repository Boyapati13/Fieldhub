# FieldHub 20 production image (Ubuntu 24.04 matches requirements.txt pins)
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/fieldhub/venv/bin:$PATH"

RUN apt-get update -qq \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        python3 \
        python3-venv \
        python3-dev \
        build-essential \
        postgresql-client \
        libpq-dev \
        libpq5 \
        libldap2-dev \
        libsasl2-dev \
        libxml2-dev \
        libxslt1-dev \
        libjpeg-dev \
        libmagic1 \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -d /var/lib/fieldhub -s /bin/bash fieldhub \
    && mkdir -p /opt/fieldhub/app /var/lib/fieldhub/data \
    && chown -R fieldhub:fieldhub /opt/fieldhub /var/lib/fieldhub

WORKDIR /opt/fieldhub/app

COPY requirements.txt ./
RUN python3 -m venv /opt/fieldhub/venv \
    && /opt/fieldhub/venv/bin/pip install --no-cache-dir -r requirements.txt markdown2 \
    && chown -R fieldhub:fieldhub /opt/fieldhub/venv

COPY --chown=fieldhub:fieldhub odoo ./odoo
COPY --chown=fieldhub:fieldhub addons ./addons
COPY --chown=fieldhub:fieldhub odoo-bin ./odoo-bin
COPY --chown=fieldhub:fieldhub deploy/aws/entrypoint.sh /opt/fieldhub/entrypoint.sh
RUN chmod +x /opt/fieldhub/entrypoint.sh /opt/fieldhub/app/odoo-bin

USER fieldhub

EXPOSE 8069

ENTRYPOINT ["/opt/fieldhub/entrypoint.sh"]
