"""Where image files live. Two areas:

- public:  thumbnails and watermarked previews, served to browsers (ideally via a CDN)
- private: original uploads, only handed out through the download endpoint

LocalStorage keeps both on disk (development, single server). S3Storage works with
AWS S3, Cloudflare R2, Backblaze B2, DigitalOcean Spaces, MinIO, ...
"""
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from . import config

# Keys are content-versioned (they change when a file changes), so caches may keep them forever.
IMMUTABLE = "public, max-age=31536000, immutable"


class Storage(Protocol):
    def put_public(self, key: str, data: bytes, content_type: str) -> None: ...
    def put_private(self, key: str, data: bytes, content_type: str) -> None: ...
    def get_private(self, key: str) -> bytes: ...
    def delete(self, public_keys: list[str], private_keys: list[str]) -> None: ...
    def public_url(self, key: str) -> str: ...
    def private_download(self, key: str, filename: str, ttl: int = 300) -> str | Path:
        """A short-lived URL (S3) or a local path to stream the original from."""
        ...


class LocalStorage:
    def __init__(self, root: Path):
        self.public_root = root / "public"
        self.private_root = root / "private"
        self.public_root.mkdir(parents=True, exist_ok=True)
        self.private_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)  # atomic: readers never see half a file

    def put_public(self, key, data, content_type):
        self._write(self.public_root / key, data)

    def put_private(self, key, data, content_type):
        self._write(self.private_root / key, data)

    def get_private(self, key):
        return (self.private_root / key).read_bytes()

    def delete(self, public_keys, private_keys):
        for root, keys in ((self.public_root, public_keys), (self.private_root, private_keys)):
            for key in keys:
                (root / key).unlink(missing_ok=True)

    def public_url(self, key):
        return f"{config.MEDIA_BASE_URL}/{key}"

    def private_download(self, key, filename, ttl=300):
        return self.private_root / key


class S3Storage:
    def __init__(self):
        import boto3
        from botocore.config import Config

        if not (config.S3_PUBLIC_BUCKET and config.S3_PRIVATE_BUCKET):
            raise RuntimeError("STORAGE=s3 needs S3_PUBLIC_BUCKET and S3_PRIVATE_BUCKET")
        if config.MEDIA_BASE_URL.startswith("/"):
            raise RuntimeError("STORAGE=s3 needs MEDIA_BASE_URL set to the public bucket's URL or CDN domain")
        self.client = boto3.client(
            "s3",
            endpoint_url=config.S3_ENDPOINT_URL,
            region_name=config.S3_REGION,
            config=Config(retries={"max_attempts": 5, "mode": "standard"}, max_pool_connections=32),
        )

    def put_public(self, key, data, content_type):
        self.client.put_object(
            Bucket=config.S3_PUBLIC_BUCKET, Key=key, Body=data, ContentType=content_type, CacheControl=IMMUTABLE
        )

    def put_private(self, key, data, content_type):
        self.client.put_object(Bucket=config.S3_PRIVATE_BUCKET, Key=key, Body=data, ContentType=content_type)

    def get_private(self, key):
        return self.client.get_object(Bucket=config.S3_PRIVATE_BUCKET, Key=key)["Body"].read()

    def delete(self, public_keys, private_keys):
        for bucket, keys in ((config.S3_PUBLIC_BUCKET, public_keys), (config.S3_PRIVATE_BUCKET, private_keys)):
            if keys:
                self.client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in keys], "Quiet": True})

    def public_url(self, key):
        return f"{config.MEDIA_BASE_URL}/{key}"

    def private_download(self, key, filename, ttl=300):
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": config.S3_PRIVATE_BUCKET,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{filename}"',
            },
            ExpiresIn=ttl,
        )


@lru_cache(maxsize=1)
def get_storage() -> Storage:
    if config.STORAGE == "s3":
        return S3Storage()
    if config.STORAGE == "local":
        return LocalStorage(config.MEDIA_DIR)
    raise RuntimeError(f"Unknown STORAGE '{config.STORAGE}' (use 'local' or 's3')")
