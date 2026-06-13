# 🤖 SYSTEM_DIRECTIVE: GBrain Medical Knowledge Base Roadmap

> **[AGENT INSTRUCTION]** 
> You are an autonomous coding agent operating in a CLI environment. 
> This document is your master blueprint. You must execute this project strictly phase by phase. 
> Do NOT proceed to the next phase until the user explicitly confirms the current phase passes the verification criteria.
> Always write modular, type-hinted, and well-documented Python code.

## 🏗️ 1. PROJECT OVERVIEW
**Goal:** Build a "GBrain-style" RAG and AI-Agent backend to process 500+ complex medical/clinical PPTs (exported as PDFs), extract unique pages, convert them into atomic markdown notes with knowledge graphs, and serve them via an Anthropic MCP (Model Context Protocol) Server for downstream agent assembly.

**Tech Stack Constraints:**
- **Language:** Python 3.10+
- **PDF Processing:** `PyMuPDF` (fitz) - *Crucial: use stream processing, avoid dumping images to disk before deduplication.*
- **Image Hashing:** `imagehash`, `Pillow`
- **Database:** `PostgreSQL` + `pgvector` (via `psycopg2` or `asyncpg` + `sqlalchemy`)
- **API Server:** Official Python `mcp` SDK (Model Context Protocol)
- **VLM/LLM:** User will provide API keys for models (e.g., OpenAI, Qwen, or Anthropic). Use `litellm` or direct SDKs.

## 🌍 1.5 GLOBAL LANGUAGE CONSTRAINT (CRITICAL)
- **Primary Language:** Simplified Chinese (简体中文).
- **Enforcement:** 
  1. ALL code comments, UI labels, API responses, and database schemas must support UTF-8 Chinese characters. Include `# -*- coding: utf-8 -*-` and use `encoding='utf-8'` for all file I/O operations.
  2. ALL generated content (Markdown summaries, JSON tags, Extracted entities) MUST be strictly in Simplified Chinese.
  3. The Agent MUST communicate with the user and write SOP instructions in Simplified Chinese. No English fallbacks allowed for user-facing content.

---

## 🚀 2. EXECUTION PHASES

### Phase 1: In-Memory Deduplication Pipeline
**Objective:** Parse raw multi-page PDFs, deduplicate pages using dual-signal hashing (Vision + Text), and save only unique assets.

- [ ] **1.1 Setup Directory Structure:**
  - Create `/data/raw_pdfs/` (Input)
  - Create `/data/unique_pages_pdf/` (Output PDFs)
  - Create `/data/thumbnails/` (Output JPGs)
- [ ] **1.2 Create `src/ingestion/dedup_engine.py`:**
  - Implement a `PDFProcessor` class using `fitz`.
  - For each page, extract plain text (`page.get_text()`) and calculate MD5 hash.
  - For each page, render a low-res pixmap (DPI~100) and calculate `pHash` (perception hash) using `imagehash`.
  - **Logic:**
    - If `pHash` distance == 0 AND Text MD5 match -> `STATUS: EXACT_DUPLICATE` (Discard).
    - If `pHash` distance < 5 AND Text MD5 mismatch -> `STATUS: SUSPECTED_UPDATE` (Keep, flag for review).
    - Else -> `STATUS: UNIQUE` (Keep).
- [ ] **1.3 Asset Extraction:**
  - For `UNIQUE` and `SUSPECTED_UPDATE` pages, save a single-page PDF to `/data/unique_pages_pdf/` and a 800px width thumbnail to `/data/thumbnails/`.
  - Maintain a local SQLite DB `dedup_ledger.db` tracking `(original_file, original_page, unique_id, status)`.

**🛑 Phase 1 Verification:**
- Agent must write a short script to process 3 sample PDFs from `/data/raw_pdfs/` and output statistics of deduplication. Wait for user approval before moving to Phase 2.

---

### Phase 2: Atomic Knowledge Extraction (VLM to Markdown)
**Objective:** Convert deduplicated visual assets into structured Markdown notes with Knowledge Graph Entities.

- [ ] **2.1 Setup Vault Directory:**
  - Create `/data/obsidian_vault/`
- [ ] **2.2 Create `src/extraction/vlm_parser.py`:**
  - Write a script that reads unparsed images from `/data/thumbnails/`.
  - Construct a Prompt asking the VLM to extract information based on the image and OCR text. 
  - **CRITICAL PROMPT INSTRUCTION:** "所有输出的键值对内容必须严格使用简体中文 (Simplified Chinese)。如果遇到英文专有名词，请保留英文或提供通用中文翻译。"
  - Extract the following into a JSON schema:
    - `Summary` (Text description of the slide)
    - `Entities`: `{"projects": [], "institutions": [], "business_domain": []}`
    - `Typed_Links`: `{"solves_pain_point": [], "applicable_scenario": []}`
- [ ] **2.3 Markdown Generator:**
  - Parse the JSON response from the VLM.
  - Write to `/data/obsidian_vault/{unique_id}.md` with standard YAML Frontmatter.
  - Include local links `![[{unique_id}.jpg]]` and the raw text extracted from Phase 1.

**🛑 Phase 2 Verification:**
- Agent must process 5 thumbnails, generate 5 `.md` files, and print their content to the console for the user to inspect the YAML structure and Chinese language compliance.

---

### Phase 3: PostgreSQL Vector DB & MCP Server (The API Layer)
**Objective:** Load Markdown data into pgvector and expose it via the Model Context Protocol so AI clients can natively query it.

- [ ] **3.1 DB Initialization (`src/db/init_db.py`):**
  - Connect to PostgreSQL. Enable `CREATE EXTENSION IF NOT EXISTS vector;`.
  - Create table `clinical_pages` (id, source_file, content_text, embedding `vector(1536)`, entities JSONB).
- [ ] **3.2 Embedding Pipeline (`src/db/embedder.py`):**
  - Read all files in `/data/obsidian_vault/`.
  - Generate embeddings for the `Summary` + `Raw Text` using standard text embedding models.
  - Upsert to PostgreSQL.
- [ ] **3.3 Build MCP Server (`src/server/mcp_server.py`):**
  - Use the Python `mcp` SDK.
  - Expose Tool: `search_clinical_slides(query: str, filters: dict = None)`
    - Implement Hybrid Search: Vector similarity (`<->`) + JSONB entity matching.
    - Return a list of matched slide IDs, summaries, and local file paths.
  - Expose Tool: `merge_presentation(slide_ids: list, output_name: str)`
    - Use `fitz` to merge the specified single-page PDFs from `/data/unique_pages_pdf/` into a new complete PDF file in `/outputs/`.

**🛑 Phase 3 Verification:**
- Agent must provide explicit instructions on how to add this Python MCP Server to the client config (e.g., `claude_desktop_config.json`) and successfully start the server locally.

---

### Phase 4: Agentic Assembly (SOP Definition)
**Objective:** Define the system prompts (Skills/SOPs) that govern how downstream Agents use the MCP Server to build presentations.

- [ ] **4.1 Create `skills/clinical-pitch-deck-assembler.md`:**
  - Write a natural language SOP file.
  - Instruct the Agent on the standard procedure: 1) Ask user for target audience (e.g., Hospital vs. Government). 2) Call `search_clinical_slides` via MCP. 3) Propose a PPT outline. 4) Call `merge_presentation` via MCP.
  - **Constraint:** The Agent's internal reasoning can be any language, but the final proposed outline, slide titles, descriptions, and all chat replies to the user MUST be exclusively in Simplified Chinese (简体中文).

**✅ FINAL VERIFICATION:**
- Run an end-to-end test via Claude Desktop using the MCP Server.

---
## 🛠️ INSTRUCTIONS FOR AGENT:
If you understand this roadmap, reply ONLY with:
"**Roadmap loaded. I am ready to begin Phase 1. Shall I generate the directory structure and write `dedup_engine.py` now?**"