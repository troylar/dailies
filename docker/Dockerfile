# A shared Dailies server. See docs/server.md. Every download is pinned by its hash.
FROM python:3.15-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY docker/requirements.txt docker/build-requirements.txt /build/
RUN python -m venv /server \
    && /server/bin/pip install --require-hashes --only-binary=:all: -r /build/requirements.txt \
    && python -m venv --system-site-packages /tools \
    && /tools/bin/pip install --require-hashes --only-binary=:all: -r /build/build-requirements.txt
COPY pyproject.toml PYPI.md LICENSE /source/
COPY dailies /source/dailies
RUN PATH=/tools/bin:$PATH pip wheel --no-deps --no-build-isolation -w /build /source \
    && /server/bin/pip install --no-deps --no-index /build/dailies_tracker-*.whl \
    && /server/bin/pip uninstall -y pip

FROM python:3.15-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f
LABEL org.opencontainers.image.source="https://github.com/troylar/dailies" org.opencontainers.image.licenses="MIT"
ENV PATH=/server/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp \
    DAILIES_SERVER_SETTINGS=/dailies/settings.toml
COPY --from=build /server /server
RUN mkdir -m 0700 /dailies && chown 10001:10001 /dailies
WORKDIR /dailies
USER 10001:10001
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s CMD ["dailies-server", "health", "--serving"]
ENTRYPOINT ["dailies-server"]
CMD ["serve"]
