# Testing (Unit + Integration)

## Alcance
- Unit tests: no requieren Postgres ni DATABASE_URL.
- Integration tests: requieren Postgres activo y DATABASE_URL válido.

## Levantar Postgres local
Usamos Docker Compose con un servicio `db`.

- Usuario: `iptakedown`
- Password: `iptakedown`
- Base de datos: `iptakedown_test`
- Puerto: `5432`

Comando rápido:
- `make db-up`

## DATABASE_URL
Formato recomendado:

```
postgresql://iptakedown:iptakedown@localhost:5432/iptakedown_test
```

## Scripts reproducibles
- Unit tests:
  - `./scripts/test_unit.sh`
- Integration tests:
  - `./scripts/test_integration.sh`

## Comandos rápidos (Makefile)
- `make test-unit`
- `make test-integration`
- `make db-up`
- `make db-down`
