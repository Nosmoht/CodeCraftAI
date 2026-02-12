PROFILE ?= gpu-nvidia
ENVIRONMENT ?= private
PROJECT ?= localai
E2E_ARGS ?=

CONTAINER_RUNTIME := $(shell \
	if command -v podman >/dev/null 2>&1; then \
		echo podman; \
	elif command -v docker >/dev/null 2>&1; then \
		echo docker; \
	fi)

COMPOSE := $(CONTAINER_RUNTIME) compose
LOCAL_COMPOSE_FILES := -f docker-compose.yml
ifeq ($(ENVIRONMENT),private)
LOCAL_COMPOSE_FILES += -f docker-compose.override.private.yml
endif
ifeq ($(ENVIRONMENT),public)
LOCAL_COMPOSE_FILES += -f docker-compose.override.public.yml
endif

.PHONY: start stop clean test ollama-pull-state e2e-test

start:
	python start_services.py --profile $(PROFILE) --environment $(ENVIRONMENT)

stop:
	$(COMPOSE) -p $(PROJECT) $(LOCAL_COMPOSE_FILES) down || true
	@if [ -f supabase/docker/docker-compose.yml ]; then \
		$(COMPOSE) -p $(PROJECT) -f supabase/docker/docker-compose.yml down || true; \
	fi

clean:
	$(COMPOSE) -p $(PROJECT) $(LOCAL_COMPOSE_FILES) down -v --remove-orphans || true
	@if [ -f supabase/docker/docker-compose.yml ]; then \
		$(COMPOSE) -p $(PROJECT) -f supabase/docker/docker-compose.yml down -v --remove-orphans || true; \
	fi

test:
	@set -eu; \
	HOST="$${BIND_IP:-}"; \
	if [ -z "$$HOST" ] && [ -f .env ]; then \
		HOST="$$(sed -n 's/^BIND_IP=//p' .env | head -n 1 | tr -d '\r')"; \
	fi; \
	HOST="$${HOST:-127.0.0.1}"; \
	echo "Running stack smoke tests against $$HOST..."; \
	check_codes() { \
		name="$$1"; \
		url="$$2"; \
		expected_codes="$$3"; \
		code="$$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$$url" || true)"; \
		match=0; \
		for expected in $$expected_codes; do \
			if [ "$$code" = "$$expected" ]; then \
				match=1; \
				break; \
			fi; \
		done; \
		if [ "$$match" -ne 1 ]; then \
			echo "FAILED: $$name expected HTTP $$expected_codes, got $$code ($$url)"; \
			exit 1; \
		fi; \
		echo "OK: $$name -> HTTP $$code"; \
	}; \
	health_body="$$(curl -fsS --max-time 10 "http://$$HOST:8100/health")"; \
	echo "$$health_body" | grep -q '"status":"ok"' || { \
		echo "FAILED: fabric-api health payload unexpected: $$health_body"; \
		exit 1; \
	}; \
	echo "OK: fabric-api health payload"; \
	check_codes "open-webui" "http://$$HOST:8080" "200 302"; \
	check_codes "n8n" "http://$$HOST:5678" "200 302"; \
	check_codes "flowise" "http://$$HOST:3001" "200 302"; \
	check_codes "supabase-kong" "http://$$HOST:8000" "401 200 404"; \
	echo "All smoke tests passed."

ollama-pull-state:
	@set -eu; \
	RUNTIME="$(CONTAINER_RUNTIME)"; \
	if [ -z "$$RUNTIME" ]; then \
		echo "state=error"; \
		echo "No container runtime found (podman/docker)."; \
		exit 1; \
	fi; \
	MODELS="$${OLLAMA_PULL_MODELS:-}"; \
	if [ -z "$$MODELS" ] && [ -f .env ]; then \
		MODELS="$$(sed -n 's/^OLLAMA_PULL_MODELS=//p' .env | head -n 1 | tr -d '\r')"; \
	fi; \
	MODELS="$${MODELS:-qwen2.5-coder:7b,deepseek-r1:7b,mirage335/NVIDIA-Nemotron-Nano-9B-v2-virtuoso:latest}"; \
	echo "expected_models=$$MODELS"; \
	PULL_STATUS="$$( $$RUNTIME inspect ollama-pull-llama --format '{{.State.Status}}' 2>/dev/null || echo missing )"; \
	LOGS="$$( $$RUNTIME logs --tail 400 ollama-pull-llama 2>&1 || true )"; \
	if $$RUNTIME ps --format '{{.Names}}' | grep -qx 'ollama'; then \
		AVAILABLE="$$( $$RUNTIME exec ollama ollama list 2>/dev/null | awk 'NR>1 {print $$1}' || true )"; \
	else \
		AVAILABLE=""; \
	fi; \
	MISSING=""; \
	OLDIFS="$$IFS"; IFS=','; \
	for MODEL in $$MODELS; do \
		MODEL="$$(printf '%s' "$$MODEL" | sed 's/^[[:space:]]*//;s/[[:space:]]*$$//')"; \
		[ -z "$$MODEL" ] && continue; \
		if ! printf '%s\n' "$$AVAILABLE" | grep -Fxq "$$MODEL"; then \
			if [ -z "$$MISSING" ]; then MISSING="$$MODEL"; else MISSING="$$MISSING,$$MODEL"; fi; \
		fi; \
	done; \
	IFS="$$OLDIFS"; \
	ERROR_LINES="$$(printf '%s\n' "$$LOGS" | grep -Ei 'Warning: could not pull model tag|Error: pull model manifest|unauthorized|denied|not found|timed out|timeout|TLS|connection refused' || true)"; \
	if [ -n "$$ERROR_LINES" ]; then \
		echo "state=error"; \
		echo "pull_container_status=$$PULL_STATUS"; \
		[ -n "$$MISSING" ] && echo "missing_models=$$MISSING"; \
		printf '%s\n' "$$ERROR_LINES" | tail -n 20; \
		exit 1; \
	fi; \
	if [ -z "$$MISSING" ]; then \
		echo "state=all_pulled"; \
		echo "pull_container_status=$$PULL_STATUS"; \
		exit 0; \
	fi; \
	if [ "$$PULL_STATUS" = "running" ]; then \
		echo "state=still_pulling"; \
		echo "pull_container_status=$$PULL_STATUS"; \
		echo "missing_models=$$MISSING"; \
		exit 0; \
	fi; \
	echo "state=error"; \
	echo "pull_container_status=$$PULL_STATUS"; \
	echo "missing_models=$$MISSING"; \
	echo "Pull is not running and requested models are still missing."; \
	exit 1

e2e-test:
	python scripts/e2e_test.py --profile $(PROFILE) --environment $(ENVIRONMENT) $(E2E_ARGS)
