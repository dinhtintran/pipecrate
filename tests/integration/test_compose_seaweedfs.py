"""End-to-end: SeaweedFS object storage with generated credentials and buckets.

Run with: uv run pytest -m integration   (needs Docker; pulls chrislusf/seaweedfs:4.52)
"""

import socket
import subprocess
import uuid

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError

from pipecrate.service import ProjectService

pytestmark = pytest.mark.integration


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def env_values(project_dir) -> dict[str, str]:
    lines = (project_dir / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def s3_client(port: int, key: str, secret: str):
    return boto3.client("s3", endpoint_url=f"http://127.0.0.1:{port}", region_name="us-east-1",
                        aws_access_key_id=key, aws_secret_access_key=secret,
                        config=Config(s3={"addressing_style": "path"},
                                      retries={"max_attempts": 2}))


@pytest.fixture
def storage_project(tmp_path, shipped_registry):
    service = ProjectService(shipped_registry)
    port = free_port()
    service.init(tmp_path, f"pc-it-{uuid.uuid4().hex[:8]}", ["seaweedfs"])
    spec = tmp_path / "pipecrate.yaml"
    spec.write_text(spec.read_text().replace(
        "      enabled: true\n",
        f"      enabled: true\n      config:\n        ports:\n          s3: {port}\n"
        "        buckets: [bronze, silver, gold, landing]\n", 1))
    service.generate(tmp_path)
    subprocess.run(["./scripts/init-env.sh"], cwd=tmp_path, check=True, capture_output=True)
    adapter = service.runtime(tmp_path)
    yield tmp_path, adapter, port
    adapter.down(remove_volumes=True)


def test_seaweedfs_buckets_credentials_and_persistence(storage_project):
    project_dir, adapter, port = storage_project
    adapter.validate()
    adapter.up()

    # `up` waits for health, and health requires the buckets: they must exist right away.
    status = {s.service: s for s in adapter.status()}
    assert status["seaweedfs"].health == "healthy"

    env = env_values(project_dir)
    s3 = s3_client(port, env["SEAWEEDFS_S3_ACCESS_KEY"], env["SEAWEEDFS_S3_SECRET_KEY"])
    assert sorted(b["Name"] for b in s3.list_buckets()["Buckets"]) == [
        "bronze", "gold", "landing", "silver"]
    s3.put_object(Bucket="bronze", Key="raw/hello.csv", Body=b"id,name\n1,a\n")

    with pytest.raises(ClientError):
        s3_client(port, "wrong", "credentials").list_buckets()

    # Secrets from .env never appear in logs returned by PipeCrate.
    assert env["SEAWEEDFS_S3_SECRET_KEY"] not in adapter.logs("seaweedfs", tail=2000)

    # Data and buckets survive stop/start; bucket creation is idempotent.
    adapter.down()
    adapter.up()
    assert s3.get_object(Bucket="bronze", Key="raw/hello.csv")["Body"].read() == b"id,name\n1,a\n"
    assert len(s3.list_buckets()["Buckets"]) == 4
