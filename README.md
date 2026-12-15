# IDVision Match Keys — BigQuery + Python / Posit

## Inicio
1. Descomprimir en una carpeta corporativa aprobada y abrir `IDVision_MatchKeys.ipynb` desde JupyterLab en esa carpeta. Seleccionar kernel Python. Si falta `google-cloud-bigquery`, instalar mediante el método permitido por la empresa.
2. En CONFIG, sustituir `REPLACE_OL_DATASET` por el dataset real; verificar g2, región, dataset de desarrollo existente, permiso de escritura y presupuesto por consulta. La autenticación usa el entorno corporativo existente. No se solicitan llaves.
3. Copiar el catálogo completo `fraudzipcity_data.txt` a `reference/`. Tiene encabezado, delimitador tab y dos campos. No se incluye una muestra para evitar publicar claves con catálogo incompleto.
4. Ejecutar celdas en orden. Iniciar con un día (ejemplo, 1 marzo 2025). Se generan tablas aisladas por run ID. Si la conversión temporal falla, cambiar formato y/o zona con evidencia; jamás omitir la condición temporal. Formatos soportados: `legacy`, `db2`, `iso`, patrón explícito de BigQuery PARSE_DATETIME.
5. Autorizar expresamente el procesamiento de direcciones únicas en el kernel de Posit solo si las políticas corporativas permiten esa transferencia. No se descargan SSN, teléfonos, identificadores de persona ni tablas completas al parser. El SQL y los resultados permanecen en BigQuery. Si no se permite transferir calles, será necesario desplegar un parser aprobado dentro de la infraestructura de BigQuery; no está implementado en este paquete.
6. Revisar métricas y, opcionalmente, activar publicación de candidato en dev. Para producción, reconciliar contra lote legacy y obtener aprobación. No hay publicación productiva automática. La limpieza manual elimina intermedios de este run; conservar el resultado publicado si corresponde. Configurar expiración/retención del dataset según políticas internas.

## Archivos
- `IDVision_MatchKeys.ipynb`: notebook maestro por celdas.
- `pipeline.py`: conexión, orquestación, controles, catálogo, parsing por lotes, publicación dev, comparación exacta y proyección alternativa.
- `address_parser.py`: reconstrucción de constantes y regex desde capturas de R, sin certificación de equivalencia. Usa re de Python, no ICU.
- `sql/01_oltdb.sql`: JOIN de event/personal, filtros y conversión Perm2Party.
- `sql/02_dci.sql`: JOIN con Credit Inquiry, 31 campos.
- `sql/03_prepare.sql`: limpieza de campos necesarios para salida y parser.
- `sql/04_matchkeys.sql`: construcción de claves y salida de 17 columnas.
- `tests/test_parser.py`: siete pruebas sintéticas locales de componentes del parser. Ejecutar `python -m unittest discover -s tests -v` desde la raíz.

## Correspondencia con código legacy
- `create_dci_table_mg.py`, `dcitable_create_template.sql`: 01 y 02 SQL + pipeline.
- `dcitable_drop_template.sql`: aislamiento por ejecución y cleanup explícito, no DROP de fuentes.
- `dci_to_hive_mg.py`: eliminado; consultas directas.
- `export_matchkeys_to_csv2_v2.r`: 03 SQL, parser, 04 SQL.
- `address_regex_parsing_mg.r`, `address_constants_mg.r`: parser + 03/04 SQL.
- `flog_utils.r`: auditoría agregada de jobs en pipeline.
- `fraudzipcity_data.txt`: carga original en tabla ZIP por ejecución.
- `build_spark_tables.py`, `spark_table_template_v2_1.sql`: publicación de tabla nativa dev de 17 campos.
- `spark_table_template_alternate3.sql`: proyección opcional de 15 columnas, no reproduce reglas alternativas desconocidas.

## Limitaciones / decisiones explícitas
- `obs_date` reemplaza provisionalmente a `data_date`; observación de coincidencia con rqst_date no prueba equivalencia en ambos orígenes. `version` e `instance_id` son filtros opcionales; no se agregan al JOIN ni se deduplican registros arbitrariamente. Revisar multiplicidades y seleccionar versiones/instancias aprobadas.
- El formato real de rqst_id sigue sin identificarse: el diagnóstico anterior falló al 100%. DB2 es solo un candidato. Zona America/Chicago es un ejemplo no confirmado, especialmente por DST. El código falla ante fechas inválidas o PARTY_ID nulo; no corrige silenciosamente. Verificar equivalencia de Perm2Party con charperm2party.
- Credit Inquiry se selecciona por límites UTC observados (2025-01-01 06:00 y 2026-01-01 06:00), no por año de obs_date. Se puede seleccionar fuentes explícitamente si cambian límites. Se filtran por rango de timestamps reconstruidos; se conserva multiplicidad del INNER JOIN. Los conteos de DCI/OL no equivalen a tasa de match.
- Las constantes y regex fueron transcritas/reconstruidas de fotos: puntuación, orden de alternativas, casos ambiguos y semántica ICU/PCRE pueden diferir. El parser es ejecutable, no un placeholder, pero debe compararse con resultados R. Los casos especiales se construyen según las fórmulas visibles. El tratamiento de NULL textual y los campos originales puede diferir del formato intermedio Hive/CSV. Se conserva timestamp nativo y se genera fecha según zona configurada. No se genera PHONE_MATCHKEY porque el export estándar no lo publica.
- Los espacios de padding de Match Keys se conservan. No se truncan los campos por límites VARCHAR; las validaciones bloquean publicación si hay excesos. No se deduplican consultas. La tabla final dev está particionada mensualmente y se crea por ejecución; no hay MERGE histórico productivo ni clustering elegido.
- Alternate3 solo tiene esquema conocido; la proyección usa medianoche en zona configurada y orden alternativo; no es equivalencia funcional. No activar sin revisar.
- No se ha ejecutado ninguna consulta en el entorno corporativo. Las pruebas locales no prueban SQL, autenticación, costos, ni equivalencia contra R. El límite máximo de bytes es por consulta, no total, y puede no ser suficiente para las fuentes externas. La auditoría está en memoria/notebook; no es persistencia operativa centralizada. Usar ejecución secuencial de las celdas y nuevo run para cambios de configuración.
