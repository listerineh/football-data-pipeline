"""Object storage behind one small interface: a local directory for development
and tests, S3 in AWS. DuckDB reads both through ``uri()``."""

import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlparse

if TYPE_CHECKING:
    import duckdb
    from mypy_boto3_s3 import S3Client


class Storage(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def list(self, prefix: str) -> list[str]: ...

    def uri(self, key: str) -> str: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"key escapes storage root: {key}")
        return path

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def list(self, prefix: str) -> list[str]:
        base = self._path(prefix)
        if not base.exists():
            return []
        if base.is_file():
            return [prefix]
        return sorted(str(p.relative_to(self.root)) for p in base.rglob("*") if p.is_file())

    def uri(self, key: str) -> str:
        return str(self._path(key))


class S3Storage:
    def __init__(self, bucket: str, client: "S3Client | None" = None) -> None:
        import boto3

        self.bucket = bucket
        if client is None:
            from botocore.config import Config

            # With a custom endpoint (Floci, LocalStack, MinIO) bucket subdomains do
            # not resolve, so use path-style URLs. boto3 reads AWS_ENDPOINT_URL itself.
            path_style = Config(s3={"addressing_style": "path"}) if os.environ.get("AWS_ENDPOINT_URL") else None
            client = boto3.client("s3", config=path_style)
        self._s3 = client

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self._s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get_bytes(self, key: str) -> bytes:
        return self._s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key: str) -> bool:
        resp = self._s3.list_objects_v2(Bucket=self.bucket, Prefix=key, MaxKeys=1)
        return any(obj["Key"] == key for obj in resp.get("Contents", []))

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        paginator = self._s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
        return sorted(keys)

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{key}"


def from_url(url: str) -> Storage:
    """``s3://bucket`` or a local path."""
    if url.startswith("s3://"):
        return S3Storage(url.removeprefix("s3://").strip("/"))
    return LocalStorage(Path(url))


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def s3_secret_sql(env: "os._Environ[str] | dict[str, str]") -> str:
    """CREATE SECRET statement for DuckDB's httpfs.

    On AWS the credential chain (the Lambda role) is enough. Against a local
    emulator DuckDB does not read AWS_ENDPOINT_URL, so the endpoint, path-style
    URLs and the emulator's static credentials are set explicitly.
    """
    endpoint = env.get("AWS_ENDPOINT_URL")
    if not endpoint:
        return "CREATE OR REPLACE SECRET aws (TYPE s3, PROVIDER credential_chain)"
    url = urlparse(endpoint)
    parts = {
        "KEY_ID": env.get("AWS_ACCESS_KEY_ID", "test"),
        "SECRET": env.get("AWS_SECRET_ACCESS_KEY", "test"),
        "REGION": env.get("AWS_REGION", env.get("AWS_DEFAULT_REGION", "us-east-1")),
        "ENDPOINT": url.netloc,
    }
    if env.get("AWS_SESSION_TOKEN"):
        parts["SESSION_TOKEN"] = env["AWS_SESSION_TOKEN"]
    options = ", ".join(f"{k} {_sql_literal(v)}" for k, v in parts.items())
    use_ssl = "true" if url.scheme == "https" else "false"
    return f"CREATE OR REPLACE SECRET aws (TYPE s3, {options}, URL_STYLE 'path', USE_SSL {use_ssl})"


def duckdb_connect(storage: Storage) -> "duckdb.DuckDBPyConnection":
    """DuckDB connection that can read and write wherever ``storage`` points.

    In Lambda the filesystem is read-only except /tmp, so the image ships the
    httpfs extension in DUCKDB_EXTENSION_DIRECTORY and DuckDB never downloads
    at runtime.
    """
    import duckdb

    con = duckdb.connect(config={"home_directory": os.environ.get("DUCKDB_HOME", "/tmp")})
    ext_dir = os.environ.get("DUCKDB_EXTENSION_DIRECTORY")
    if ext_dir:
        con.execute(f"SET extension_directory = '{ext_dir}'")
    if isinstance(storage, S3Storage):
        con.execute("INSTALL httpfs; LOAD httpfs")  # INSTALL is a no-op when already in extension_directory
        con.execute(s3_secret_sql(os.environ))
    return con
