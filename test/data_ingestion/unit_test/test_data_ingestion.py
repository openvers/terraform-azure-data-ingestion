"""
Unit Test: HTTP-triggered Azure Function File Upload

This deployment test verifies an HTTP-triggered Azure Function that accepts
multipart file uploads in the "files" field and writes them to Azure Blob
Storage. The uploaded filename is supplied by the multipart request.

The test sends a sample JSON payload to the function's HTTP endpoint and then
checks that the file has been correctly written to the storage container. This ensures the
function's HTTP integration and Blob Storage write logic are functioning as intended.

Environment Variables Required:
 - AZURE_STORAGE_ACCOUNT_NAME: Name of the destination storage account.
 - AZURE_TARGET_CONTAINER_NAME: Name of the destination Blob container.
 - AZURE_STORAGE_ACCOUNT_KEY: Access key for the destination storage account.
 - AZURE_FUNCTION_API_ENDPOINT: Function hostname, without the https:// prefix.
 - AZURE_FUNCTION_API_X_KEY: Function key sent in the X-functions-key header.

Local Testing Steps:
```
terraform -chdir=./test/service_account init && \
terraform -chdir=./test/service_account apply -auto-approve

terraform -chdir=./test/data_ingestion init && \
terraform -chdir=./test/data_ingestion apply -auto-approve

export AZURE_FUNCTION_API_ENDPOINT=$(terraform -chdir=./test/data_ingestion output -raw function_api_endpoint)
export AZURE_FUNCTION_API_X_KEY=$(terraform -chdir=./test/data_ingestion output -raw function_default_x_key)
export AZURE_STORAGE_ACCOUNT_NAME=$(terraform -chdir=./test/data_ingestion output -raw bronze_bucket_name)
export AZURE_TARGET_CONTAINER_NAME=$(terraform -chdir=./test/data_ingestion output -raw bronze_bucket_container_name)
export AZURE_STORAGE_ACCOUNT_KEY=$(terraform -chdir=./test/data_ingestion output -raw bronze_bucket_key)

cd test/data_ingestion/unit_test
# Ensure you have installed dependencies: pip install pytest requests adlfs
python3 -m pytest -m 'local and env'

cd ../../..
terraform -chdir=./test/data_ingestion destroy -auto-approve
terraform -chdir=./test/service_account destroy -auto-approve
```
"""

import io
import json
import logging
import os
import uuid

import adlfs
import pytest
import requests

# Environment Variables
AZURE_STORAGE_ACCOUNT_NAME = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
AZURE_TARGET_CONTAINER_NAME = os.getenv("AZURE_TARGET_CONTAINER_NAME")
AZURE_STORAGE_ACCOUNT_KEY = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
AZURE_FUNCTION_API_ENDPOINT = f"https://{os.getenv('AZURE_FUNCTION_API_ENDPOINT')}"
AZURE_FUNCTION_API_X_KEY = os.getenv("AZURE_FUNCTION_API_X_KEY")

assert AZURE_STORAGE_ACCOUNT_NAME is not None
assert AZURE_TARGET_CONTAINER_NAME is not None
assert AZURE_STORAGE_ACCOUNT_KEY is not None
assert AZURE_FUNCTION_API_ENDPOINT is not None
assert AZURE_FUNCTION_API_X_KEY is not None


def _upload_file(endpoint, function_key, filename, payload):
    return requests.post(
        url=endpoint,
        headers={
            "X-functions-key": function_key,
        },
        files=[("files", (filename, io.BytesIO(json.dumps(payload).encode("utf-8"))))],
    )


def _read_blob(fs, sa_container, filename):
    with fs.open(os.path.join(sa_container, filename), "r") as f:
        return json.load(f)


def _verify_http_function_file_upload(
    endpoint, function_key, sa_bucket, sa_container, payload, **filesystem_kwargs
):
    filename = f"test-env-{str(uuid.uuid4())}.json"
    response = _upload_file(endpoint, function_key, filename, payload)

    assert response.status_code == 200, f"Function HTTP call failed: {response.text}"

    fs = adlfs.AzureBlobFileSystem(
        account_name=sa_bucket,
        **filesystem_kwargs,
    )
    stored_payload = _read_blob(fs, sa_container, filename)

    assert stored_payload["test_value"] == payload["test_value"]


@pytest.mark.local
@pytest.mark.env
def test_azure_env_http_function_file_upload(payload=None):
    """Verify HTTP file ingestion using environment-provided function and storage keys.

    Args:
        payload (dict, optional): JSON payload; generated randomly when None.
    """
    logging.info("Pytest | Test HTTP Function File Upload with Environment Credentials")
    if payload is None:
        payload = {"test_value": str(uuid.uuid4())}

    _verify_http_function_file_upload(
        endpoint=AZURE_FUNCTION_API_ENDPOINT,
        function_key=AZURE_FUNCTION_API_X_KEY,
        sa_bucket=AZURE_STORAGE_ACCOUNT_NAME,
        sa_container=AZURE_TARGET_CONTAINER_NAME,
        payload=payload,
        account_key=AZURE_STORAGE_ACCOUNT_KEY,
    )
