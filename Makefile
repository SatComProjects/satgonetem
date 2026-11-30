DOCKER ?= docker
IMAGE_REPO ?= jariassuarez/sgnt
SATELLITE_TAG ?= satellite
GROUND_STATION_TAG ?= ground-station
SATELLITE_IMAGE ?= $(IMAGE_REPO):$(SATELLITE_TAG)
GROUND_STATION_IMAGE ?= $(IMAGE_REPO):$(GROUND_STATION_TAG)
DOCKER_BUILD_FLAGS ?=

.PHONY: all docker-images docker-satellite docker-ground-station docker-push docker-clean help

all: docker-images

docker-images: docker-satellite docker-ground-station ## Build both satellite and ground-station Docker images

docker-satellite: ## Build the satellite Docker image
	$(DOCKER) build $(DOCKER_BUILD_FLAGS) --target satellite -t $(SATELLITE_IMAGE) docker

docker-ground-station: ## Build the ground-station Docker image
	$(DOCKER) build $(DOCKER_BUILD_FLAGS) --target ground-station -t $(GROUND_STATION_IMAGE) docker

docker-push: ## Push both satellite and ground-station Docker images
	$(DOCKER) push $(SATELLITE_IMAGE)
	$(DOCKER) push $(GROUND_STATION_IMAGE)

docker-clean: ## Remove locally built satellite and ground-station Docker images
	$(DOCKER) image rm -f $(SATELLITE_IMAGE) $(GROUND_STATION_IMAGE)

help: ## Show available make targets
	@echo "Targets:"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-24s %s\n", $$1, $$2}'
	@echo ""
	@echo "Variables:"
	@echo "  DOCKER               = $(DOCKER)"
	@echo "  IMAGE_REPO           = $(IMAGE_REPO)"
	@echo "  SATELLITE_IMAGE      = $(SATELLITE_IMAGE)"
	@echo "  GROUND_STATION_IMAGE = $(GROUND_STATION_IMAGE)"
	@echo "  DOCKER_BUILD_FLAGS   = $(DOCKER_BUILD_FLAGS)"
