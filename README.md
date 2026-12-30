# Indian Contract Intelligence Agent (ICIA)

An AI-powered contract intelligence platform for analysing Indian legal documents, retrieving relevant legal context, and generating grounded responses with supporting references.

## Overview

The Indian Contract Intelligence Agent (ICIA) is designed to make contract review and legal-document exploration more structured and accessible. It combines document ingestion, semantic retrieval, optional neural reranking, and LLM-based response generation in a FastAPI backend.

The system also contains dedicated services for contract analysis and contract comparison, alongside authentication, observability, and evaluation utilities.

## Key Capabilities

- **Document ingestion:** Accepts legal documents for processing and storage, with configurable upload and processing limits.
- **Text processing and chunking:** Splits extracted document content into retrieval-friendly chunks with configurable chunk size and overlap.
- **Semantic embeddings:** Uses FastEmbed (ONNX) with the multilingual E5-small embedding model (384-dimensional vectors by default).
- **Vector retrieval:** Stores and retrieves vector representations using PostgreSQL with pgvector.
- **Hybrid retrieval and reranking:** The project includes retrieval and reranking services, with an optional local cross-encoder reranker based on `jinaai/jina-reranker-v1-tiny-en`.
- **Grounded generation:** Uses the Groq API for LLM-backed responses, with configurable model, context limits, output limits, retries, and timeouts.
- **Contract intelligence:** Includes services for contract analysis and contract comparison.
- **Legal retrieval:** Provides a separate legal retrieval service for searching relevant legal context.
- **API and service health:** Exposes a FastAPI application with health services, request IDs, structured error responses, and telemetry/logging setup.
- **Authentication:** Supports JWT-based authentication configuration and a bootstrap-token setting for controlled setup workflows.
- **Evaluation tooling:** Includes scripts and test directories for retrieval, reranking, and evaluation workflows.

## Architecture

At a high level, the application is organised into the following stages:

1. **Ingestion** – documents are accepted and managed through the ingestion and storage services.
2. **Processing and indexing** – content is prepared, chunked, and converted into embeddings.
3. **Persistence** – application data and vector representations are managed through PostgreSQL/pgvector; Redis is configured for supporting runtime services.
4. **Retrieval** – query embeddings are used to retrieve relevant document context.
5. **Reranking (optional)** – a local cross-encoder can refine the candidate ranking before generation.
6. **Generation** – the Groq provider generates responses using the retrieved context.
7. **API delivery** – FastAPI exposes the application functionality through versioned API routes.

```mermaid
flowchart TD
    A[Legal documents] --> B[Ingestion and processing]
    B --> C[Chunking]
    C --> D[Embedding model]
    D --> E[(PostgreSQL + pgvector)]
    Q[User query] --> R[Retrieval service]
    E --> R
    R --> S{Reranker enabled?}
    S -- Yes --> T[Cross-encoder reranking]
    S -- No --> U[Retrieved context]
    T --> U
    U --> V[Groq LLM generation]
    V --> W[Grounded response]
```

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend API | Python, FastAPI |
| Data validation and settings | Pydantic, pydantic-settings |
| Database | PostgreSQL |
| Vector search | pgvector |
| Cache / supporting services | Redis |
| Embeddings | FastEmbed / ONNX Runtime, multilingual E5-small |
| Reranking | Jina AI cross-encoder reranker (optional) |
| LLM provider | Groq API |
| ORM / migrations | SQLAlchemy, Alembic |
| Deployment | Docker, Docker Compose |
| Testing and evaluation | pytest and project evaluation scripts |

## Project Structure

The repository is organised by application responsibility:

```text
ICA-RAG/
├── app/
│   ├── api/             # API routes and endpoints
│   ├── core/            # Settings, logging, and application concerns
│   ├── db/              # Database and resource management
│   ├── models/          # Data models
│   ├── observability/   # Request IDs and telemetry
│   ├── schemas/         # API and data schemas
│   ├── security/        # Authentication and security components
│   ├── services/
│   │   ├── agents/
│   │   ├── contracts/   # Contract analysis and comparison
│   │   ├── evaluation/
│   │   ├── generation/  # LLM provider and generation
│   │   ├── indexing/    # Embedding and indexing
│   │   ├── ingestion/   # Document ingestion and storage
│   │   ├── legal/       # Legal retrieval
│   │   ├── reranking/   # Cross-encoder reranking
│   │   └── retrieval/   # Retrieval pipeline
│   └── main.py          # FastAPI application entry point
├── docker/
├── docs/
├── migrations/          # Alembic migrations
├── scripts/             # Search, evaluation, and data utilities
├── templates/            # HTML templates
├── tests/
├── docker-compose.yml
└── README.md
```

## Getting Started

### Prerequisites

- Python environment compatible with the project dependencies
- Docker and Docker Compose
- Git
- A Groq API key for LLM-backed generation

### 1. Clone the repository

```bash
git clone https://github.com/AkshatBhatnagar29/ICA-RAG.git
cd ICA-RAG
```

### 2. Configure environment variables

Create a local `.env` file in the project root. The application reads settings from environment variables and the `.env` file.

At minimum, configure values appropriate for your environment:

```env
APP_ENV=development
LOG_LEVEL=INFO

DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/contract_intelligence
REDIS_URL=redis://localhost:6379/0

GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-20b

AUTH_JWT_SECRET=replace_with_a_long_random_secret
AUTH_ISSUER=icia
AUTH_AUDIENCE=icia-api
AUTH_ACCESS_TOKEN_MINUTES=30

RERANKER_ENABLED=false
```

For production, use strong unique secrets and managed credentials. The application configuration requires `AUTH_JWT_SECRET` to contain at least 32 characters in production and rejects a configured bootstrap token in production. Do not commit your `.env` file or API keys.

### 3. Start supporting services

The repository includes a Docker Compose configuration for the API, PostgreSQL with pgvector, and Redis.

```bash
docker compose up --build
```

The Compose configuration maps the API to port `8000`, PostgreSQL to host port `5433`, and Redis to port `6379`. When connecting from the host, make sure your `DATABASE_URL` uses the mapped PostgreSQL port. Containers communicate with the database using the Compose service hostname `postgres`.

### 4. Access the API

Once the API container is running, open:

- API base URL: `http://localhost:8000`
- Interactive Swagger documentation: `http://localhost:8000/docs`
- Alternative API documentation: `http://localhost:8000/redoc`

The configured health-check route is `/api/v1/health`.

> Note: Database migrations and any application-specific initialisation should be run according to the migration and setup scripts in the repository.

## Configuration

Application settings are managed through `app/core/config.py`. Common configuration options include:

| Variable | Purpose |
|---|---|
| `APP_ENV` | Runtime environment, such as development or production |
| `LOG_LEVEL` | Application logging level |
| `DATABASE_URL` | PostgreSQL connection string |
| `REDIS_URL` | Redis connection string |
| `GROQ_API_KEY` | API key for Groq-backed generation |
| `GROQ_MODEL` | Groq model identifier |
| `EMBEDDING_PROVIDER` | `fastembed` (default) or `compact`, which runs the same model in less memory |
| `EMBEDDING_MODEL` | Embedding model |
| `EMBEDDING_DIMENSION` | Embedding vector dimension; default is 384 |
| `DEMO_MODE` | Lets visitors open a private sample workspace that is deleted after 24 hours |
| `RERANKER_ENABLED` | Reorders the first 10 results of Ask and Evidence Explorer with a local cross-encoder. Better first results, about 100 to 200 MB more memory and roughly a second per search on one CPU core |
| `RERANKER_MODEL` | Cross-encoder model identifier |
| `GENERATION_MAX_CONTEXT_TOKENS` | Maximum context budget for generation |
| `GENERATION_MAX_OUTPUT_TOKENS` | Maximum generated output token budget |
| `AUTH_JWT_SECRET` | JWT signing secret |
| `AUTH_ACCESS_TOKEN_MINUTES` | Access-token lifetime in minutes |
| `LOCAL_STORAGE_ROOT` | Local document storage directory |

Refer to `app/core/config.py` for the complete list of settings and defaults.

## Legal sources

`corpora/aila-2019` holds the AILA dataset: 82 statute sections and 186 Supreme Court of India judgments. Set `BUNDLED_LEGAL_CORPUS=true` to load it into the database on startup. Search it in Legal Intelligence, or choose it in Ask ICIA. It covers mostly criminal, constitutional and service law, and does not include the Indian Contract Act. See `corpora/aila-2019/README.md` for the licence and limits.

`corpora/contract-law` holds the Indian Contract Act 1872, the Specific Relief Act 1963 and the Sale of Goods Act 1930, section by section, and is loaded by the same setting. It is the source chosen by default.

## Deploy on Render

`render.yaml` describes a free web service and a free PostgreSQL database. In Render, create a Blueprint from this repository and enter `GROQ_API_KEY` when asked. Migrations run on every start.

Free plan limits: the service sleeps after 15 minutes without traffic, uploaded files are lost on restart, scanned PDFs are not read (`OCR_ENABLED=false`), and the free database expires 30 days after it is created.

## Evaluation and Tests

The repository includes scripts for evaluation and retrieval workflows, including:

- `scripts/evaluate.py`
- `scripts/evaluate_reranking.py`
- `scripts/evaluate_contracts.py` (contract search on 116 questions, see `corpora/contract-evaluation`)
- `scripts/run_golden_eval.py`
- `scripts/search.py`
- `scripts/smoke_mvp.py`

Tests are organised under `tests/unit`, `tests/integration`, and `tests/evaluation`.

Run the test suite in your configured Python environment:

```bash
uv sync
uv run pytest
```

Five tests need dataset files under `data/`, which are not in the repository.

Run individual evaluation scripts with the Python interpreter after configuring the required environment variables and data:

```bash
python scripts/evaluate.py
python scripts/evaluate_reranking.py
```

Check each script's arguments and prerequisites before running it.

## Security Notes

- Keep API keys, database credentials, and JWT secrets in environment variables or a secrets manager.
- Never commit `.env`, private keys, or production credentials.
- Use a strong `AUTH_JWT_SECRET` (at least 32 characters in production).
- Do not configure `AUTH_BOOTSTRAP_TOKEN` in production.
- Restrict database and Redis network access in deployed environments.
- Treat generated legal content as an AI-assisted aid, not a substitute for advice from a qualified legal professional. Verify important interpretations against the original contract and applicable law.




**Repository:** https://github.com/AkshatBhatnagar29/ICA-RAG
