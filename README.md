# football-data-pipeline

[English](#english) · [Español](#español)

## English

A scheduled data pipeline that turns Copa Libertadores and Copa Sudamericana pages from es.wikipedia.org into quality-checked, partitioned Parquet and serves it through a small query API. It runs locally against a folder and on AWS (Lambda, Step Functions, EventBridge Scheduler, S3, API Gateway) provisioned with Terraform.

It replaces two one-off scrapers. Running today's quality rules over the old scraper's output showed that 1,055 of its 2,436 Libertadores rows (43%) were duplicates, and it still missed 277 matches. Numbers and commands are in [`docs/verified-facts.md`](docs/verified-facts.md).

### How it works

```
EventBridge Scheduler (weekly)
  └─► Step Functions
        ├─► ingest (Lambda)     fetch 24 pages, 1 req/s ─► raw/html/…            (kept for re-parsing)
        │                        parse + validate        ─► staging/matches/…     (valid rows)
        │                                                ─► quarantine/…          (rejected rows + reasons)
        └─► transform (Lambda)  DuckDB SQL              ─► curated/matches/tournament=…/season=…/*.parquet
                                                         ─► curated/team_seasons.parquet, altitude_effect.parquet
API Gateway ─► api (Lambda, FastAPI + DuckDB over Parquet)
```

- **Parser** (`parse.py`): finds match tables by their header text (Local / Resultado / Visitante, Local en la ida / Vuelta), not by position, and walks the heading hierarchy to label each match's stage. Two-legged tie tables expand into two matches with the return leg's score flipped.
- **Quality** (`quality.py`): every row is valid or quarantined with explicit reasons: team that looks like a date, unparsed score, match not played, date outside the season, same team on both sides, duplicate.
- **Transform** (`transform.py`): joins team locations from a seed; a team name the seed maps to more than one city is marked `ambiguous` and gets no altitude instead of a guessed one.
- **API** (`api.py`): `GET /matches`, `/teams/{team}/seasons`, `/stats/altitude`, `/runs/latest`, `/health`.

### Run it locally

```bash
uv sync
uv run fdp ingest            # fetches 24 pages from es.wikipedia.org, about 30 s
uv run fdp transform
uv run fdp serve             # http://127.0.0.1:8000/docs
```

`DATA_URL` (or `--data-url`) selects storage: `./data` by default, `s3://bucket` for AWS.

### Infrastructure

Terraform in [`terraform/`](terraform): modules `storage` (S3 bucket with versioning, SSE, TLS-only policy, lifecycle; ECR with immutable tags and scan on push), `jobs` (two Lambda functions with per-job IAM scoped to S3 prefixes, Step Functions with retries, weekly schedule, failure alarm to SNS) and `api` (read-only Lambda behind an HTTP API with throttling and access logs).

CI runs `terraform fmt`, `validate`, `tflint`, `trivy config` and `terraform test` with a mocked provider. Nothing is applied from CI. To deploy:

```bash
cd terraform
terraform init -backend-config="bucket=<state-bucket>" -backend-config="key=fdp.tfstate" -backend-config="region=us-east-1"
terraform plan -var image_tag=<git-sha> -out=tfplan   # review, then tflint + trivy, then apply tfplan
```

To try the whole stack without an AWS account, see the Floci section below.

Estimated cost, not measured: a weekly run uses seconds of Lambda time and a few MB of S3, so it should stay within the AWS free tier except ECR image storage (cents per month).

### Run it on emulated AWS (Floci)

[Floci](https://github.com/floci-io/floci) is an MIT-licensed local AWS emulator. `terraform/envs/floci` deploys the same three modules to it: S3, ECR, the Lambda functions as real containers, Step Functions, EventBridge Scheduler, API Gateway v2, IAM, CloudWatch Logs and alarms, SNS. Its provider only accepts a local endpoint and fake keys, and a `terraform test` checks that a real AWS endpoint is rejected.

```bash
make floci-e2e            # Floci up, two-phase plan/apply, image build, state machine run, API calls
make floci-e2e OFFLINE=1  # same, with the committed fixture pages uploaded to S3 instead of Wikipedia
make floci-down
```

Needs Docker, uv, trivy and Terraform 1.10+ (`brew install hashicorp/tap/terraform`, or `TF=tofu` with OpenTofu). Results go to `floci-results/<utc>.json`. The `floci-e2e` GitHub workflow runs the offline variant on every push to `main`.

What changes for the emulator: Floci injects `AWS_ENDPOINT_URL` into each Lambda container; boto3 reads it, and DuckDB's httpfs gets the endpoint, path-style URLs and the emulator's keys from `s3_secret_sql`. On AWS the same code uses the Lambda role's credential chain.

This is an emulator. Latency and durations measured on it describe Floci on one machine, not AWS.

### Tests

```bash
uv run pytest        # 49 tests: parser against two committed Wikipedia snapshots, quality rules, ingest -> transform -> API, S3 via moto
```

### Design decisions

- **Keep the raw HTML.** Pages are stored before parsing, so a parser fix can be replayed over history without fetching Wikipedia again. Costs about 26 MB per full run.
- **Quarantine, never drop.** The old scripts skipped what they could not parse, which hid the duplicate rows. Here every rejected row is written with its reasons and counted in the run manifest.
- **DuckDB instead of dbt or Spark.** The full dataset is a few thousand rows; DuckDB reads JSON and S3 and writes partitioned Parquet from SQL inside a Lambda. There is no lineage UI or model tests as dbt would give.
- **Wikipedia only on a schedule.** The market value scraper reads Transfermarkt, whose terms forbid automated scraping, so it is not part of the scheduled pipeline.

### License

MIT. Test fixtures are Wikipedia content under CC BY-SA 4.0.

---

## Español

Un pipeline de datos programado que convierte las páginas de la Copa Libertadores y la Copa Sudamericana de es.wikipedia.org en Parquet particionado y validado, y lo expone con una API de consulta. Corre en local sobre una carpeta y en AWS (Lambda, Step Functions, EventBridge Scheduler, S3, API Gateway) con Terraform.

Reemplaza dos scrapers de un solo uso. Al pasar las reglas de calidad actuales sobre la salida del scraper viejo, 1.055 de sus 2.436 filas de Libertadores (43 %) eran duplicados, y aun así le faltaban 277 partidos. Los números y comandos están en [`docs/verified-facts.md`](docs/verified-facts.md).

### Cómo funciona

1. EventBridge Scheduler dispara Step Functions cada semana.
2. **ingest**: baja 24 páginas (1 pedido por segundo), guarda el HTML crudo, parsea, valida y escribe filas válidas en `staging/` y rechazadas en `quarantine/` con su motivo.
3. **transform**: SQL en DuckDB que une ubicaciones de equipos y escribe Parquet particionado por torneo y temporada, más tablas de rendimiento por equipo y por diferencia de altitud.
4. **api**: FastAPI + DuckDB leyendo el Parquet directamente.

### Cómo correrlo

```bash
uv sync
uv run fdp ingest
uv run fdp transform
uv run fdp serve
```

### Correrlo en AWS emulado (Floci)

[Floci](https://github.com/floci-io/floci) es un emulador local de AWS con licencia MIT. `terraform/envs/floci` despliega los mismos tres módulos: S3, ECR, las Lambdas como contenedores reales, Step Functions, EventBridge Scheduler, API Gateway v2, IAM, CloudWatch y SNS. Su provider solo acepta un endpoint local y llaves falsas; un `terraform test` verifica que rechace un endpoint real de AWS.

```bash
make floci-e2e            # levanta Floci, plan/apply en dos fases, imagen, ejecución y llamadas a la API
make floci-e2e OFFLINE=1  # igual, con las páginas de fixtures subidas a S3 en vez de Wikipedia
make floci-down
```

Requiere Docker, uv, trivy y Terraform 1.10+ (`brew install hashicorp/tap/terraform`, o `TF=tofu`). Es un emulador: los tiempos medidos describen Floci en una máquina, no AWS.

### Decisiones de diseño

- **Guardar el HTML crudo**: un arreglo del parser se puede re-ejecutar sobre el histórico sin volver a pedir las páginas.
- **Cuarentena, nunca descartar**: cada fila rechazada queda escrita con sus motivos y contada en el manifiesto de la corrida.
- **DuckDB en vez de dbt o Spark**: son unos miles de filas; DuckDB lee JSON y S3 y escribe Parquet particionado dentro de una Lambda.
- **Solo Wikipedia en el cronograma**: Transfermarkt prohíbe el scraping automatizado en sus términos, así que no se programa.

### Licencia

MIT. Las fixtures de test son contenido de Wikipedia bajo CC BY-SA 4.0.
