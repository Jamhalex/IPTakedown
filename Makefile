.PHONY: test-unit test-integration db-up db-down

test-unit:
	./scripts/test_unit.sh

test-integration:
	./scripts/test_integration.sh

db-up:
	docker compose up -d db

db-down:
	docker compose down
