import os
import io
from typing import Iterable
from minio import Minio
from minio.error import S3Error


from shared.config import MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY

def get_minio() -> Minio:
    """
    Returns a configured Minio client based on env vars.
    MINIO_ENDPOINT may be 'http://minio:9000' or 'https://minio:9000' or 'localhost:9000'.
    """
    endpoint = MINIO_ENDPOINT.replace("http://", "").replace("https://", "")
    secure = MINIO_ENDPOINT.startswith("https://")
    return Minio(endpoint, access_key=MINIO_ACCESS_KEY, secret_key=MINIO_SECRET_KEY, secure=secure)


def ensure_bucket(client: Minio, bucket: str) -> None:
    """
    Make sure the bucket exists; create it if it does not.
    """
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)


def put_bytes(bucket: str, object_name: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    """
    Uploads raw bytes to MinIO. Wraps the bytes in a BytesIO stream as required by put_object.
    """
    client = get_minio()
    ensure_bucket(client, bucket)
    buf = io.BytesIO(data)
    client.put_object(bucket, object_name, data=buf, length=len(data), content_type=content_type)


def put_file(bucket: str, object_name: str, file_path: str) -> None:
    """
    Uploads a local file to MinIO.
    """
    client = get_minio()
    ensure_bucket(client, bucket)
    client.fput_object(bucket, object_name, file_path)


def get_file(bucket: str, object_name: str, target_path: str) -> None:
    """
    Downloads an object from MinIO to a local path.
    """
    client = get_minio()
    client.fget_object(bucket, object_name, target_path)


def get_object_bytes(bucket: str, object_name: str) -> bytes:
    """
    Reads an object fully into memory and returns its bytes.
    """
    client = get_minio()
    resp = client.get_object(bucket, object_name)
    try:
        return resp.read()
    finally:
        resp.close()
        resp.release_conn()


def list_objects(bucket: str, prefix: str) -> Iterable:
    """
    Lists objects under a given prefix (recursive).
    Yields MinIO Object instances (with .object_name).
    """
    client = get_minio()
    return client.list_objects(bucket, prefix=prefix, recursive=True)
