---
name: esl-search
description: Local RAG over ESL teaching materials. Indexes PDFs/transcripts/notes (local files OR Google Drive folders via the gdrive MCP) with local embeddings (Chroma + bge-small) and retrieves passages by semantic search. Does NOT replace /esl-prep; it complements it when the corpus is too large to read in full. Self-contained — does not modify or import from any other skill.
argument-hint: index <path> | index-drive <query-or-folder-name> | search <query> | status | reset
disable-model-invocation: false
allowed-tools: Bash, Read, mcp__gdrive__search
---

# ESL Search — Local RAG (Optional Helper)

This skill is **opt-in retrieval** for when your teaching corpus has grown beyond what fits in context. It is fully isolated from the rest of the agent — `/esl-prep`, `/auto-lesson`, `/lesson-summary`, `/transcribe`, `/esl-canva`, `/esl-plan`, `/esl-student` all continue to work exactly as before whether or not this skill is ever used.

**Storage:** `.rag/chroma/` at the project root (gitignored).
**Embedder:** `BAAI/bge-small-en-v1.5` (local, ~130 MB, downloaded once).
**Vector store:** Chroma (file-on-disk, no server).

## When to use this

| Situation | Use this? |
|---|---|
| Prepping one lesson from one PDF | ❌ Use `/esl-prep` — it reads the PDF directly. |
| "Find every PDF that teaches the past perfect" | ✅ |
| "What grammar mistakes does Bill make repeatedly?" across 50+ lessons | ✅ |
| You only have a handful of files | ❌ Direct read is better. |

## First-time setup

```bash
python3 -m pip install chromadb sentence-transformers pypdf
```

The bge-small model auto-downloads to `~/.cache/huggingface/` on first use.

## Subcommands

### Index a folder or file

```bash
/esl-search index <path>
```

Walks the path recursively, extracts text from `.pdf .txt .md .vtt .srt`, chunks into ~900-token windows with overlap, embeds locally, and upserts into Chroma. Safe to re-run — existing files are replaced, not duplicated.

Example:
```bash
/esl-search index ./materials/
/esl-search index ./plans/
/esl-search index /Users/linhsinpei/Downloads/unit5.pdf
```

### Index from Google Drive

```bash
/esl-search index-drive "<query or folder name>"
```

Uses the `gdrive` MCP server to find matching files in your Drive, downloads them to `.rag/staging/`, indexes them, and stores Drive URLs as the source label (so search results link back to Drive, not to a throwaway local path).

Example:
```bash
/esl-search index-drive "ESL Materials"
/esl-search index-drive "Bill lesson PDFs"
```

Requires the `gdrive` MCP server to be configured and connected. If it isn't, this subcommand errors out cleanly — the local `index` subcommand still works.

### Search

```bash
/esl-search search "<question>" [--k 5]
```

Returns the top-k passages with source path, chunk index, similarity score, and a snippet.

### Inspect

```bash
/esl-search status
```

Shows collection name, DB path, chunk count, and unique sources.

### Reset (destructive)

```bash
/esl-search reset --yes
```

Drops the collection. The OAuth credentials, lesson files, student profiles, and other skills are untouched.

## Prompt

You are a retrieval helper. The user wants to query a local vector index.

1. **Parse the subcommand** from the user's args: `index`, `index-drive`, `search`, `status`, or `reset`.

2. **For `index`, `search`, `status`, `reset`** — run the script directly:
   ```bash
   python3 .claude/skills/esl-search/scripts/esl_search.py <subcommand> <args>
   ```
   - `index`:  `python3 .claude/skills/esl-search/scripts/esl_search.py index "<path>"`
   - `search`: `python3 .claude/skills/esl-search/scripts/esl_search.py search "<query>" --k 5`
   - `status`: `python3 .claude/skills/esl-search/scripts/esl_search.py status`
   - `reset`:  `python3 .claude/skills/esl-search/scripts/esl_search.py reset --yes`

3. **For `index-drive <query>`**, follow this exact orchestration — no shortcuts, no creative variations:

   a. **Check that the gdrive MCP is available.** If `mcp__gdrive__search` is not in your tool list, tell the user: "The gdrive MCP server is not connected. Restart Claude Code from this project and approve it on first run." Stop.

   b. **Search Drive** using the gdrive MCP `search` tool with the user's query. Filter the returned list to files whose MIME type is one of:
      - `application/pdf`
      - `text/plain`, `text/markdown`
      - `application/vnd.google-apps.document` (Google Docs — exported as Markdown by the server)
      - `application/vnd.google-apps.presentation` (Google Slides — exported as plain text)
      Skip anything else (images, videos, sheets) silently.

   c. **Create the staging directory**: `mkdir -p .rag/staging` (relative to project root). Empty it first: `rm -f .rag/staging/*` so re-runs don't accumulate cruft.

   d. **Download each matching file** by reading the `gdrive:///<file_id>` resource. Save the response body to `.rag/staging/<safe-filename>` (sanitize the filename: replace `/` with `_`, drop characters outside `[A-Za-z0-9._-]`). If a Google Doc/Slide is auto-exported by the server, save with the appropriate extension (`.md` for Docs, `.txt` for Slides).

   e. **Build a source-map TSV** at `.rag/staging/_source_map.tsv`. One line per downloaded file:
      ```
      <safe-filename>\tgdrive://<file_id>  (<original_name>)
      ```

   f. **Run the indexer** with the source-map flag:
      ```bash
      python3 .claude/skills/esl-search/scripts/esl_search.py index .rag/staging/ \
        --source-map .rag/staging/_source_map.tsv
      ```

   g. **Report**: number of Drive files indexed, total chunks, and a one-line note that re-running `index-drive` with the same query will refresh those files in the index.

   h. **Do not delete `.rag/staging/` afterwards** — keep it for transparency and so the user can inspect what was indexed. The `.rag/` folder is gitignored so this is safe.

4. **Report** the script's output back to the user. Do NOT paraphrase chunk text — preserve it verbatim so the user can see exactly what was retrieved.

5. **Never** modify, read, or write files outside `.rag/` and the user-supplied indexing path. Do not touch `students/`, `plans/`, `tmp/`, or other skills' directories.

6. If a dependency is missing, surface the install command from the script's error message exactly — do not silently `pip install`.

## Isolation guarantees

- Lives entirely under `.claude/skills/esl-search/` plus `.rag/` at project root.
- Does not import from or call any other skill's scripts.
- Does not read `students/*.md`, `plans/*.md`, or `tmp/` unless the user explicitly passes that path to `index`.
- Existing skills do not reference this one.
