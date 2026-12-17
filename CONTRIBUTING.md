# Contribuir

1. Mantén los datos de ejemplo ficticios: nada de cuentas, clientes, URLs ni secretos reales.
2. Documenta cualquier nueva regla de negocio en la documentación del proyecto (en español y en inglés cuando corresponda) y actualiza su `CHANGELOG.md`.
3. Añade casos normales, límites y errores a `tests/` y al catálogo `tests/casos_prueba.md`.
4. Respeta las puertas de calidad de cada proyecto: `ruff check`, `ruff format --check`, `mypy --strict` y `pytest` con cobertura mínima del 85 %.
5. No afirmes compatibilidad de producción ni resultados de pruebas que no hayas ejecutado en la plataforma indicada.
6. Ejecuta `./build-all.sh` antes de enviar cambios.
