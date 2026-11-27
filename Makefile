# Run the whole pipeline on Floci, a local AWS emulator. Nothing here talks to
# a real AWS account: the Terraform root in terraform/envs/floci only accepts a
# local endpoint and uses fake credentials.
#
#   make floci-e2e            live run: the ingest Lambda fetches Wikipedia
#   make floci-e2e OFFLINE=1  simulated data: committed fixture pages from S3
#   make floci-down           stop Floci and forget its state
#
# TF=tofu works too (OpenTofu). Terraform must be 1.10 or newer.

TF ?= terraform
FLOCI_ENDPOINT ?= http://localhost:4566
ENV_DIR := terraform/envs/floci
IMAGE_TAG := floci
OFFLINE ?=

export AWS_ACCESS_KEY_ID := test
export AWS_SECRET_ACCESS_KEY := test
export AWS_REGION := us-east-1
export AWS_DEFAULT_REGION := us-east-1
export AWS_ENDPOINT_URL := $(FLOCI_ENDPOINT)
export TF

.PHONY: floci-up floci-deploy floci-run floci-e2e floci-down

floci-up:
	docker compose -f docker-compose.floci.yml up -d
	uv run python scripts/floci_e2e.py --wait-ready

# Two phases: the ECR repository must exist before the image can be tagged
# with its URI, and the Lambda functions need that image to exist.
# Each phase is planned to a file and the reviewed plan is applied.
floci-deploy:
	$(TF) -chdir=$(ENV_DIR) init -input=false
	$(TF) -chdir=$(ENV_DIR) plan -input=false -target=module.storage -out=tfplan-storage
	$(TF) -chdir=$(ENV_DIR) apply -input=false tfplan-storage
	docker build -t "$$($(TF) -chdir=$(ENV_DIR) output -raw repository_url):$(IMAGE_TAG)" .
	-docker push "$$($(TF) -chdir=$(ENV_DIR) output -raw repository_url):$(IMAGE_TAG)"
	trivy config --exit-code 1 --severity MEDIUM,HIGH,CRITICAL terraform
	$(TF) -chdir=$(ENV_DIR) plan -input=false -var image_tag=$(IMAGE_TAG) -out=tfplan
	$(TF) -chdir=$(ENV_DIR) apply -input=false tfplan

floci-run:
	uv run python scripts/floci_e2e.py $(if $(OFFLINE),--offline,)

floci-e2e: floci-up floci-deploy floci-run

floci-down:
	docker compose -f docker-compose.floci.yml down -v
	rm -rf $(ENV_DIR)/.terraform $(ENV_DIR)/terraform.tfstate* $(ENV_DIR)/tfplan*
