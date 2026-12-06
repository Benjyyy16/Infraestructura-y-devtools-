# ADR-0001: Foundation modular monolith

## Estado

Aceptado.

## Contexto

SOVIAK necesita una base segura y demostrable en 24 horas, sin API keys ni endpoints confirmados de sponsors.

## Decisión

Usar FastAPI + Pydantic v2, SQLAlchemy/Alembic y PostgreSQL en un modular monolith API-first. Los proveedores se expresan mediante una interfaz y el único proveedor activo es un mock explícito.

## Consecuencias

La entrega es ejecutable y extensible, con bajo coste operativo. La autorización, criptografía operativa y ejecución de herramientas quedan deliberadamente para fases posteriores.

