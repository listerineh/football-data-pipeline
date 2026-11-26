# syntax=docker/dockerfile:1
# One image, three Lambda handlers (ingest, transform, api), picked by each
# function's image_config.command in Terraform.
FROM public.ecr.aws/lambda/python:3.12 AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
WORKDIR /build
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv export --locked --no-dev --no-hashes --no-emit-project -o requirements.txt \
 && uv pip install --no-cache --target /opt/app -r requirements.txt \
 && uv pip install --no-cache --no-deps --target /opt/app .
# Bake the httpfs extension into the image: Lambda cannot download it at runtime.
RUN PYTHONPATH=/opt/app python -c "import duckdb; c = duckdb.connect(); c.execute(\"SET extension_directory='/opt/duckdb_extensions'\"); c.execute('INSTALL httpfs')"

FROM public.ecr.aws/lambda/python:3.12
COPY --from=build /opt/app ${LAMBDA_TASK_ROOT}
COPY --from=build /opt/duckdb_extensions /opt/duckdb_extensions
ENV DUCKDB_EXTENSION_DIRECTORY=/opt/duckdb_extensions \
    DUCKDB_HOME=/tmp
# Lambda images run as a non-root user by default.
CMD ["football_data_pipeline.handlers.api"]
