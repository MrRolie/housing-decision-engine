# The connector (hde-connector) as a container: the wheel is built in the first
# stage and only the wheel, with the connector extra, is installed in the second.
# No repository checkout reaches the final image. Every setting comes from the
# environment (HDE_CONNECTOR_*): to serve beyond the container, set
# HDE_CONNECTOR_HOST=0.0.0.0 and HDE_CONNECTOR_ALLOWED_HOSTS to the public host name.

FROM python:3.11-slim AS build
WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir uv \
 && uv export --frozen --extra connector --no-emit-project --format requirements-txt \
      --output-file /out/requirements.txt \
 && uv build --wheel --out-dir /out

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /out /tmp/out
RUN pip install --no-cache-dir --require-hashes -r /tmp/out/requirements.txt \
 && pip install --no-cache-dir --no-deps /tmp/out/*.whl \
 && rm -rf /tmp/out \
 && useradd --system --no-create-home hde
USER hde
EXPOSE 8000
ENTRYPOINT ["hde-connector"]
