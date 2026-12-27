# Milestone 6: local Chroma and SentenceTransformers RAG

## Setup

1. Install from the repository root using `.\.venv\Scripts\python.exe -m pip install -e .`.
2. Chroma runs embedded in the Python process. No separate server, account, API key or Docker container is needed. Vectors persist at `<ASSISTANT_DATA_DIR>/chroma`.
3. Optionally set these environment variables in the PowerShell session before launching:

```powershell
$env:ASSISTANT_EMBEDDING_MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
# Optional: choose an absolute persistent directory
# $env:ASSISTANT_CHROMA_DIR = 'D:\AssistantData\chroma'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The first indexing request downloads the public embedding model from Hugging Face. Later runs use its local cache. No Hugging Face token is required for this public model. The model runs locally on CPU. Model identity selects a separate Chroma collection: after changing models, reindex the folders. Existing SQLite hashed vectors are automatically migrated by indexing when the corresponding Chroma IDs are missing.

For generated answers configure the existing LLM provider key locally and select an available model through `/api/v1/llm/default-model`. The offline echo model tests plumbing but cannot demonstrate answer quality. Retrieval and evaluation do not require a live LLM.

## Implementation and API checklist

- Persistent Chroma stores document embeddings; SQLite stores canonical chunk text and metadata.
- SentenceTransformers embeds documents and queries with the same configured model.
- Incremental indexing uses file hashes, stable chunk IDs and idempotent upserts. Missing vectors are automatically repaired. `repair: true` forces reindexing.
- UTF-8 `.txt`, `.md`, `.csv`, `.json` files are supported. PDF, DOCX and binary files are unsupported. Each file is limited to 10 MiB. Failed files appear in the response and can be retried after correction.
- `POST /api/v1/rag/index` accepts `{"folder":".","repair":false}` and returns counts plus per-file outcomes.
- `POST /api/v1/rag/index/jobs` enqueues the same operation using M4 jobs; inspect `/api/v1/jobs` and `/api/v1/feed/history` for status and per-file progress.
- Retrieval combines keyword overlap and cosine similarity. Every source must still exist, match its indexed hash and belong to an approved root. A permission or source change during answer generation returns 409 rather than stale text.
- `POST /api/v1/rag/ask` accepts `{"question":"What is the Orion budget?","top_k":4}` and returns passages, stable IDs, file hashes, character offsets, matches, scores, numeric conflict hints and usage.
- `PUT /api/v1/rag/quality` saves an editable set. `GET` retrieves it. `POST /api/v1/rag/quality/run?top_k=4` evaluates retrieval and persists dated results. `GET /api/v1/rag/quality/runs` returns chart-ready history. Quality data persists in a small SQLite file alongside Chroma.

Quality-set example:

```json
{"cases":[{"question":"What is the Orion budget?","expected_sources":["D:/AssistantData/workspace/budget.md"]}]}
```

The metric is hit@k: fraction of questions for which at least one expected file appears among the top k results passing the retrieval score threshold. This measures source retrieval, not factual answer correctness. Numeric contradiction detection is a heuristic and requires human review.

## Manual acceptance checks

1. Open `/docs` and authorize with your existing local Bearer token.
2. Approve a test workspace with `/api/v1/workspaces`. Create two UTF-8 Markdown documents: `Orion budget approved: 45000 INR` and `Orion budget revised: 60000 INR`.
3. Index the workspace; check two indexed files. Repeat and check two unchanged files. First load may take time while model weights download.
4. Ask about the Orion budget. Verify the answer references the returned sources; compare both passages and the conflict hint. Confirm offsets select the returned text.
5. Ask about a topic absent from the files. Verify the no-evidence response. Similarity thresholds are heuristics: assess unknown-question behavior on your actual documents.
6. Modify one file. Before reindexing, it must not return its old content. Reindex and verify only the changed file is rewritten. Delete the other file and reindex; verify removal.
7. Add an invalid UTF-8 `.txt`, index, inspect its failure, fix its encoding and index again. Use `repair: true` to force a full retry or rebuild missing vectors.
8. Restart the backend and confirm passages and saved quality results remain available.
9. Save the quality-set example using your actual absolute expected path; run it and inspect the saved score/history.
10. Remove the approved workspace root; repeat the question and confirm its passages disappear.
11. Enqueue indexing with `/rag/index/jobs`; inspect the job result and per-file feed events while making other API calls.

Automated tests use temporary workspaces and data. Real answer quality requires your configured live LLM and human comparison against the source passages. Frontend source highlighting, side-by-side displays and quality charts remain UI work.
