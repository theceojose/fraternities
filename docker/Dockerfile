# Odoo 19 with the modules of this repository and the OCA modules they use.
# Build context: the root of the repository (see docker-compose.yml).
ARG ODOO_IMAGE=odoo:19.0

FROM ${ODOO_IMAGE} AS addons
USER root
RUN apt-get update -q \
    && apt-get install -qy --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY oca_dependencies.txt /src/
COPY scripts/setup_odoo.sh scripts/list_modules.py /src/scripts/
RUN SKIP_ODOO=1 SKIP_VENV=1 bash /src/scripts/setup_odoo.sh /build \
    && cp -rL /build/oca-addons /oca && cp /build/versions.txt /oca/
COPY . /repo
# Only real modules are copied: the repository also has docs and scripts.
RUN mkdir /fraternities \
    && cd /repo && python3 scripts/list_modules.py \
    | python3 -c 'import json, sys; print("\n".join(json.load(sys.stdin)))' \
    | xargs -r -I{} cp -r {} /fraternities/

FROM ${ODOO_IMAGE}
COPY --from=addons /oca /opt/addons/oca
COPY --from=addons /fraternities /opt/addons/fraternities
