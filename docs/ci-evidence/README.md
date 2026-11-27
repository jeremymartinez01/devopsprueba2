# Evidencia de CI y vulnerabilidades

Esta carpeta contiene reportes y capturas de **validaciones locales reales** de
las etapas de CI. Las capturas muestran informes HTML generados a partir de los
JSON originales de Trivy; **no son ejecuciones ni capturas de la interfaz de
GitHub Actions**. La ejecución alojada y la publicación GHCR ocurrirán al subir
el workflow a `master`.

## Antes y después

| Resultado por arquitectura | Antes | Después |
| --- | ---: | ---: |
| HIGH | 104 | 53 |
| CRITICAL | 2 | 0 |
| HIGH/CRITICAL con corrección disponible | 8 | 0 |
| HIGH/CRITICAL sin parche | 98 | 53 |
| Código de salida del control acordado | 1: bloquea | 0: supera |

Los resultados se comprobaron tanto para `linux/amd64` como para `linux/arm64`
con Trivy 0.76.2 y la misma base de vulnerabilidades. Son hallazgos por paquete:
un mismo CVE puede figurar en varios paquetes o ubicaciones, por lo que no deben
sumarse como si todos fueran CVE únicos.

- [Captura antes](before.png) y [su informe HTML](before.html).
- [Captura después](after.png) y [su informe HTML](after.html).
- [Resumen por arquitectura y digests](summary.json).
- [Reportes completos originales](reports/), con ambos JSON antes y después.
- [Checksums SHA-256 de la evidencia](SHA256SUMS).

Las 53 HIGH pendientes siguen en los JSON y en los informes completos del
workflow. No se consideran corregidas. La política elegida por el usuario
bloquea HIGH/CRITICAL **con corrección disponible**, conservando también los
hallazgos sin parche en los artefactos y en el resumen del job.

## Correcciones realizadas

1. Cambiar la base Python slim de Debian Bookworm a Debian Trixie, manteniendo
   Python 3.11 y las dependencias de negocio.
2. Aplicar los parches del sistema disponibles al construir la etapa final.
3. Retirar `pip`, `setuptools` y `wheel` de ambos entornos del runtime. Las
   herramientas de instalación solo se usan en la etapa de construcción.
4. Conservar código, modelos, migraciones, endpoints y validaciones de Django.

Entre los hallazgos corregidos o eliminados con esos cambios se encuentran los
relacionados con `libpam`, `jaraco.context` y `wheel`. Los críticos de `libsqlite3`
y `zlib` reportados en la imagen anterior ya no aparecen en el resultado final.
El cambio no consiste en excluir esos CVE mediante una lista de excepciones.

## Validaciones adicionales

- Dependencias instaladas y `pip check` sin conflictos en el entorno de CI.
- Code Build con `compileall` y Ruff correctos.
- 32 pruebas Django correctas contra PostgreSQL; cobertura global del 93 %.
- Umbral del 90 % configurado y comprobado. Un ensayo negativo al 99 % falló
  correctamente y mantuvo disponibles los informes XML y HTML.
- 32 pruebas correctas dentro de cada imagen final, ARM64 y AMD64.
- Gunicorn y ambos health checks correctos después de retirar las herramientas
  de instalación.
- 13 casos de prueba del control de tags: existente, ausente, errores HTTP,
  errores de red y tokens inválidos. Solo `404` permite publicar.
- Promoción del mismo OCI a un registry **local y temporal**, conservando el
  manifest multi-arquitectura byte por byte y su digest. No fue una publicación
  en GHCR.

Los logs de tests de ambas arquitecturas, el XML de cobertura y los resultados
estructurados del control de tags están en `reports/`. Los servicios locales de
validación son temporales y no utilizan las credenciales de la aplicación.

## Reproducir las capturas

Abrir `before.html` o `after.html` en un navegador permite capturar los informes.
Las imágenes incluidas se obtuvieron con Chrome en modo headless, por ejemplo:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --headless=new --disable-gpu --hide-scrollbars \
  --window-size=1440,1340 \
  --screenshot=/tmp/after.png \
  "file://$PWD/docs/ci-evidence/after.html"
```

Para generar evidencia alojada en GitHub: subir el workflow a `master`, abrir su
run en **Actions** y capturar el resumen de los jobs. Los reportes completos se
encuentran en **Artifacts**. Mantener estas capturas locales diferenciadas de las
futuras capturas del servicio alojado.
