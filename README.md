<p float="left">
  <img id="b-0" src="https://img.shields.io/badge/terraform-%235835CC.svg?style=for-the-badge&logo=terraform&logoColor=white" height="25px"/>
  <img id="b-1" src="https://img.shields.io/badge/Microsoft_Azure-0089D6?style=for-the-badge&logo=microsoft-azure&logoColor=white" height="25px"/>
  <img id="b-2" src="https://img.shields.io/github/actions/workflow/status/openvers/terraform-azure-data-ingestion/tf-integration-test.yml?style=flat&logo=github&label=CD%20(November%202026)" height="25px"/>
</p>

# Terraform Azure Data Ingestion Module

## Overview

This repository provides a modular Terraform implementation for deploying Python-based data ingestion applications on Azure Functions. It includes:
- Linux Function Apps configured from independent Python source directories
- Docker-based dependency installation, ZIP packaging, and deployment through Azure Blob Storage
- Function-code storage integrated with an existing Azure Key Vault customer-managed encryption key
- A shared Azure service plan and Application Insights for execution monitoring
- Configurable application settings for connecting ingestion functions to destination storage

The included example accepts file uploads through an HTTP endpoint and writes the uploaded data to a Bronze Blob Storage container. The ingestion module can be composed with a separate data lake deployment; downstream transformation and curation are handled outside this module.

## Module Structure

- Root module – Function-code storage, Azure service plan, Application Insights, and deployment of the configured Function Apps
- `modules/azure_functions_python_app/` – Python Linux Function App configuration, application settings, and run-from-package deployment
- `modules/azure_functions_zip/` – Python dependency installation, ZIP archive creation, Blob upload, and package-access SAS token
- `modules/azure_event_hub/` – Standalone Event Hub namespace, hub, and consumer group provisioning; used separately from the root module

---

## Usage

```hcl
module "data_ingestion" {
  source = "../../"

  function_app_name    = "my-data-ingestion"
  function_bucket_name = "myingestioncode"
  resource_group_name  = azurerm_resource_group.this.name
  security_group_id    = var.SECURITY_GROUP_ID
  key_vault_id         = module.data_lake.azure_key_vault_id
  key_name             = module.data_lake.azure_key_vault_key
  service_plan_name    = "my-ingestion-service-plan"

  function_apps = [
    {
      function_name           = "example-function"
      dependency_install_path = abspath("${path.module}/source")
      archive_path            = "${path.module}/source/function.zip"
      app_settings = {
        OUTPUT_BUCKET_NAME           = module.data_lake.bronze_bucket_name
        OUTPUT_BUCKET_CONTAINER_NAME = module.data_lake.bronze_bucket_container_name
        OUTPUT_BUCKET_KEY            = module.data_lake.bronze_bucket_key
      }
    }
  ]

  providers = {
    azurerm.auth_session = azurerm.auth_session
  }
}
```

## Testing

A test harness is provided in the `test/` directory. It includes:
- `test/service_account/` – Service principal, security group, and GitHub OIDC federation setup
- `test/data_ingestion/` – Supporting data lake infrastructure and HTTP-triggered Python ingestion deployment
- `test/data_ingestion/source/` – An Azure Functions/Flask application accepting multipart uploads in the `files` field
- `test/data_ingestion/unit_test/` – A Python test that uploads a sample JSON file and verifies its contents in destination Blob Storage
- Terraform outputs for function endpoints, access keys, and destination storage configuration

Run GitHub Actions locally with [nektos/act](https://nektosact.com/introduction.html). More information is available in the [GitHub repository](https://github.com/nektos/act). The deployment tests create real Azure resources and may incur charges.

## Prerequisites

```bash
# Create a private key and self-signed certificate for the pre-created Azure application.
mkdir -p ~/creds/azure
export ARM_CLIENT_CERTIFICATE_PASSWORD=$(openssl rand -base64 32)

openssl req -x509 -newkey rsa:4096 \
  -keyout ~/creds/azure/service-account.key \
  -out ~/creds/azure/service-account.crt \
  -days 365 \
  -nodes \
  -subj "/CN=terraform-azure-service-account"

# Package the certificate and private key as a PKCS#12 bundle for Terraform authentication.
openssl pkcs12 -export \
  -out ~/creds/azure/service-account.pfx \
  -inkey ~/creds/azure/service-account.key \
  -in ~/creds/azure/service-account.crt \
  -passout "pass:$ARM_CLIENT_CERTIFICATE_PASSWORD"

# Upload the public certificate to the pre-created Azure AD application/service account.
# Replace <application-client-id> with the Application (client) ID of the existing app registration.
az ad app credential reset \
  --id "<application-client-id>" \
  --cert "@~/creds/azure/service-account.crt" \
  --append

# Azure CLI certificate login requires a PEM file containing the private key and certificate.
cat ~/creds/azure/service-account.key ~/creds/azure/service-account.crt > ~/creds/azure/service-account.pem

export WORKING_DIR=$(pwd)
cat << 'EOF' | envsubst '$WORKING_DIR $ARM_CLIENT_CERTIFICATE_PASSWORD' > ~/creds/azure.secrets.envrc
export TF_VAR_SECURITY_GROUP_ID=$(terraform -chdir=$WORKING_DIR/test/service_account output -raw security_group_id 2>/dev/null || true)
export AZURE_CLIENT_ID=$(terraform -chdir=$WORKING_DIR/test/service_account output -raw service_account_client_id 2>/dev/null || true)
export AZURE_CLIENT_SECRET=$(terraform -chdir=$WORKING_DIR/test/service_account output -raw service_account_client_secret 2>/dev/null || true)

if [ -z "$AZURE_CLIENT_ID" ] || [ -z "$AZURE_CLIENT_SECRET" ]; then
  export ARM_CLIENT_ID="<application-client-id>"
  export ARM_CLIENT_CERTIFICATE_PATH="$HOME/creds/azure/service-account.pfx"
  export ARM_CLIENT_CERTIFICATE_PASSWORD="$ARM_CLIENT_CERTIFICATE_PASSWORD"

  export AZURE_CLIENT_ID=$ARM_CLIENT_ID
  export AZURE_CLIENT_CERTIFICATE_PATH=$ARM_CLIENT_CERTIFICATE_PATH
  export AZURE_CLIENT_CERTIFICATE_PASSWORD=$ARM_CLIENT_CERTIFICATE_PASSWORD
else
  export ARM_CLIENT_ID="$AZURE_CLIENT_ID"
  export ARM_CLIENT_CERTIFICATE_PATH=""
  export ARM_CLIENT_CERTIFICATE_PASSWORD=""

  export ARM_CLIENT_SECRET=$AZURE_CLIENT_SECRET
  export AZURE_CLIENT_CERTIFICATE_PATH=$ARM_CLIENT_CERTIFICATE_PATH
  export AZURE_CLIENT_CERTIFICATE_PASSWORD=$ARM_CLIENT_CERTIFICATE_PASSWORD
fi

export TF_API_TOKEN=$(cat ~/.terraform.d/credentials.tfrc.json | jq -r '.credentials."app.terraform.io".token')
EOF
```

### Local Deployment Testing

Run the following from the repository root after configuring the test harness variables and Terraform Cloud workspaces. Apply the service account setup first, then use its credentials to deploy the ingestion environment.

```bash
az login \
  --service-principal \
  --username "$ARM_CLIENT_ID" \
  --certificate ~/creds/azure/service-account.pem \
  --tenant "$ARM_TENANT_ID"
terraform login app.terraform.io

terraform -chdir=test/service_account init
terraform -chdir=test/service_account plan
terraform -chdir=test/service_account apply -auto-approve

direnv reload
terraform -chdir=test/data_ingestion init
terraform -chdir=test/data_ingestion plan
terraform -chdir=test/data_ingestion apply -auto-approve

export AZURE_STORAGE_ACCOUNT_NAME=$(terraform -chdir=test/data_ingestion output -raw bronze_bucket_name)
export AZURE_TARGET_CONTAINER_NAME=$(terraform -chdir=test/data_ingestion output -raw bronze_bucket_container_name)
export AZURE_STORAGE_ACCOUNT_KEY=$(terraform -chdir=test/data_ingestion output -raw bronze_bucket_key)
export AZURE_FUNCTION_API_ENDPOINT=$(terraform -chdir=test/data_ingestion output -raw function_api_endpoint)
export AZURE_FUNCTION_API_X_KEY=$(terraform -chdir=test/data_ingestion output -raw function_default_x_key)

python3 -m pytest test/data_ingestion/unit_test -m "local and env"

terraform -chdir=test/data_ingestion destroy -auto-approve
direnv reload
terraform -chdir=test/service_account destroy -auto-approve
```

### Manual Dispatch Testing

```bash
# Try the Terraform Read job first
act -j terraform-dispatch-plan \
  -e .github/local.json \
  -s AZURE_CLIENT_ID \
  -s AZURE_CLIENT_CERTIFICATE_PATH=/creds/azure/service-account.pfx \
  -s AZURE_CLIENT_CERTIFICATE_PASSWORD \
  -s AZURE_SUBSCRIPTION_ID \
  -s AZURE_TENANT_ID \
  -s TF_API_TOKEN \
  --remote-name $(git remote show) \
  --container-options "-v $HOME/creds/azure:/creds/azure:ro"

act -j terraform-dispatch-apply \
  -e .github/local.json \
  -s AZURE_CLIENT_ID \
  -s AZURE_CLIENT_CERTIFICATE_PATH=/creds/azure/service-account.pfx \
  -s AZURE_CLIENT_CERTIFICATE_PASSWORD \
  -s AZURE_SUBSCRIPTION_ID \
  -s AZURE_TENANT_ID \
  -s TF_API_TOKEN \
  --remote-name $(git remote show) \
  --container-options "-v $HOME/creds/azure:/creds/azure:ro"

act -j terraform-dispatch-destroy \
  -e .github/local.json \
  -s AZURE_CLIENT_ID \
  -s AZURE_CLIENT_CERTIFICATE_PATH=/creds/azure/service-account.pfx \
  -s AZURE_CLIENT_CERTIFICATE_PASSWORD \
  -s AZURE_SUBSCRIPTION_ID \
  -s AZURE_TENANT_ID \
  -s TF_API_TOKEN \
  --remote-name $(git remote show) \
  --container-options "-v $HOME/creds/azure:/creds/azure:ro"
```

### Integration Testing

```bash
# Create an artifact location to upload/download between steps locally
mkdir /tmp/artifacts

# Run the full Integration test with
act -j terraform-integration-destroy \
  -e .github/local.json \
  -s AZURE_CLIENT_ID \
  -s AZURE_CLIENT_CERTIFICATE_PATH=/creds/azure/service-account.pfx \
  -s AZURE_CLIENT_CERTIFICATE_PASSWORD \
  -s AZURE_SUBSCRIPTION_ID \
  -s AZURE_TENANT_ID \
  -s TF_API_TOKEN \
  --remote-name $(git remote show) \
  --bind=true \
  --container-options "-v $HOME/creds/azure:/creds/azure:ro" \
  --artifact-server-path /tmp/artifacts
```

### Unit Testing

```bash
act -j terraform-unit-tests \
  -e .github/local.json \
  -s AZURE_CLIENT_ID \
  -s AZURE_CLIENT_CERTIFICATE_PATH=/creds/azure/service-account.pfx \
  -s AZURE_CLIENT_CERTIFICATE_PASSWORD \
  -s AZURE_SUBSCRIPTION_ID \
  -s AZURE_TENANT_ID \
  -s TF_API_TOKEN \
  --remote-name $(git remote show) \
  --container-options "-v $HOME/creds/azure:/creds/azure:ro"
```

---

## License

See [LICENSE](./LICENSE) for details.
