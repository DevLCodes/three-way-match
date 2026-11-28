# Phases 4–6: Dataset, Reading and the Three Lanes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn any file from the DevLCodes three-way matching dataset into a validated `PurchaseOrder`, `GoodsReceipt` or `Invoice`, by the cheapest accurate route, with field accuracy measured per lane against the ground truth.

**Architecture:** A dataset module downloads case metadata and files from Hugging Face; a simulator turns cases into staggered arrivals. A shared reader turns a file into text and tables (Word directly, digital PDF from the text layer, scans through Nemotron OCR). Three lanes (purchase order, goods receipt, invoice) each run a code parser first, fall back to LLM extraction, and validate with type-specific rules. No database or queues yet: those are Phase 7, planned separately.

**Tech Stack:** Python 3.13, uv, Pydantic 2, httpx, pypdfium2, Pillow, python-docx (new), huggingface_hub (new), pytest. NVIDIA Nemotron 3.5 Parse and `nvidia/nemotron-3.5-lightning-30b-a3b` on NVIDIA hosted endpoints.

**Spec:** [docs/superpowers/specs/2026-11-28-dataset-pipeline-design.md](../specs/2026-11-28-dataset-pipeline-design.md). Read its sections *The three lanes*, *Reading each format*, *Data model* and *Measuring it* before starting.

## Global Constraints

- **One task = one learning step.** Every task follows the repo's step protocol (`CLAUDE.md`): announce, build with tests, run the step's command, show the real output with a short explanation, write `docs/steps/NN.S-<name>.md`, update `docs/LLD.md`, run `uv run python scripts/progress.py`, check outputs for secrets, commit once and push, then **stop and wait for the owner**. The last step of every task below says "Record and wait": it means all of that.
- Never invent or paraphrase output in a step record; paste what ran.
- Money is `Decimal`, never `float`. Every Pydantic model sets `extra="forbid"`.
- Dates are normalised to ISO `YYYY-MM-DD` by the models. The dataset prints at least `2026-09-15`, `09/20/2026`, `Sep 20, 2026`, `09-Oct-2026`.
- Dataset files go under `data/dataset/` (already git-ignored). Never commit them, except the two small fixtures named in Task 05.1.
- The **test split is never used for tuning**. Phases 4–6 read only `train` cases; accuracy steps sample from `train`.
- NVIDIA trial: about 40 requests a minute. Every script that calls NVIDIA waits at least 1.6 s between calls and caches results by file SHA-256 under `data/cache/`.
- `NVIDIA_API_KEY` comes from the environment (`set -a; . ~/.claude/.env; set +a`). It never appears in code, output or step records.
- Commit messages: `Step NN.S: <what>` plus the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Phase 1–2 Northwind modules (`fetch.py`, `read.py`, `match.py`, `schemas.py`) stay untouched until a later phase replaces them. New code does not import them, except the reused `render`, `parse`, `clean`, `completeness` and `extract.chat`.

## Review Focus

1. **An interrupted or repeated dataset download** must resume and reuse files already on disk, not fail or download twice. Test: `test_fetch_case_files_skips_existing` (Task 04.1).
2. **Word tables with merged cells**, where python-docx repeats the same cell's text across the merged columns, must not duplicate values. Test: `test_merged_cells_are_not_repeated` (Task 05.1).
3. **Money as printed**: `$2,280.00`, `$0.00`, `2,280.00`, `-$5.00`, `($5.00)` must all parse exactly; anything else must fail loudly, not become 0. Test: `test_parse_money_formats` (Task 06.1).
4. **A PDF with an empty or whitespace-only text layer** (a scanned PDF) must go to OCR, not produce an empty document. Test: `test_pdf_without_text_layer_goes_to_ocr` (Task 05.3).
5. **Images in odd shapes**: EXIF-rotated, RGBA or palette PNGs, or larger than 1664 × 2048, must be upright RGB within the limit before OCR. Test: `test_prepare_image_normalises` (Task 05.3).

---

### Task 04.1: Dataset access and one case per scenario

**Files:**
- Create: `src/three_way_match/dataset.py`, `scripts/explore_dataset.py`, `tests/test_dataset.py`
- Modify: `pyproject.toml` (add `huggingface_hub`), `scripts/progress.py`

**Interfaces:**
- Produces:
  - `REPO = "DevLCodes/three-way-matching-dataset"`, `DATASET_DIR = Path("data/dataset")`
  - `class CaseRecord(BaseModel)`: `case_id: str`, `split: str`, `scenario: str`, `tolerance_verdict: str`, `po_file: str`, `grn_file: str | None`, `invoice_file: str`, `duplicate_invoice_file: str | None`, `ground_truth: dict` (parsed from `ground_truth_json`). Empty strings in the source become `None`.
  - `load_cases(split: str) -> list[CaseRecord]` (downloads `data/cases_<split>.jsonl` once)
  - `fetch_case_files(case: CaseRecord) -> dict[str, Path]` keyed by role `purchase_order`, `goods_receipt`, `invoice`, `duplicate_invoice` (missing roles absent)

- [ ] **Step 1: Write failing tests** in `tests/test_dataset.py`, with `hf_hub_download` monkeypatched to copy from a temp dir and count calls:
  - `test_load_cases_parses_records`: a two-line jsonl fixture gives two `CaseRecord`s; `grn_file == ""` in the source becomes `None`; `ground_truth["invoice"]["invoice_number"]` is readable.
  - `test_fetch_case_files_maps_roles`: a missing-receipt case returns keys `{"purchase_order", "invoice"}` only.
  - `test_fetch_case_files_skips_existing`: calling twice downloads each file once.
- [ ] **Step 2:** `uv run pytest tests/test_dataset.py -q` → FAIL (module missing).
- [ ] **Step 3:** `uv add huggingface_hub`; implement `dataset.py` using `hf_hub_download(REPO, filename, repo_type="dataset", local_dir=DATASET_DIR)`; check the local path exists before calling.
- [ ] **Step 4:** tests PASS.
- [ ] **Step 5:** `scripts/explore_dataset.py`: load `train`, pick the first case of each of the 13 scenarios, fetch its files, print one line per case: case id, scenario, verdict, each role's file name and format, and the ground truth's `primary_discrepancy_note` (from the case's `discrepancies_json` when present). Run it.
- [ ] **Step 6:** Update `scripts/progress.py` to read both plans: phases 0–2 and step 3.1 from `2026-11-05-three-way-match-rebuild-design.md` (phases 1–2 labelled "(Northwind, superseded)"; phase 3 named "Local database" with only 3.1), and phases 4–14 from the spec's *Build plan* table, whose rows look like `| **4 · Dataset** | 4.1 text · 4.2 text |` (steps separated by ` · `). Step ids become `04.1` etc. Run it: it must report 13 done and next `04.1` before this step's record exists, and `04.2` after.
- [ ] **Step 7: Record and wait.** Record `docs/steps/04.1-dataset.md`.

### Task 04.2: Arrival simulator

**Files:**
- Create: `src/three_way_match/simulator.py`, `tests/test_simulator.py`

**Interfaces:**
- Consumes: `CaseRecord`, `load_cases` (04.1)
- Produces:
  - `class Arrival(BaseModel)`: `day: float`, `case_id: str`, `role: Literal["purchase_order","goods_receipt","invoice"]`, `channel: Literal["erp","warehouse","ap_inbox"]`, `dataset_path: str`, `is_duplicate: bool`
  - `schedule(cases: list[CaseRecord], seed: int = 42) -> list[Arrival]`, sorted by `day`, then `case_id`
  - Per case, offset by a case start day drawn uniformly from 0–60: PO day 0; receipt day 3–6 (absent if `grn_file is None`); invoice day 2–8; duplicate invoice 5–15 days after the invoice. A duplicate arrives with role `invoice` on channel `ap_inbox`; `is_duplicate` is metadata the pipeline never reads.

- [ ] **Step 1: Write failing tests:**
  - `test_schedule_is_repeatable`: same seed → identical list; different seed → different days.
  - `test_relative_timing_per_case`: for every case in a 200-case train sample, receipt − PO ∈ [3, 6], invoice − PO ∈ [2, 8], duplicate − invoice ∈ [5, 15].
  - `test_missing_receipt_case_has_no_receipt` and `test_duplicate_case_has_two_invoices`.
  - `test_roles_map_to_channels`: purchase_order→erp, goods_receipt→warehouse, invoice→ap_inbox.
- [ ] **Step 2:** FAIL. **Step 3:** implement with `random.Random(seed)`. **Step 4:** PASS.
- [ ] **Step 5:** `uv run python -m three_way_match.simulator --split train --cases 5` prints the merged schedule (day to one decimal, channel, case, file) and a count of invoices arriving before their receipt across all train cases.
- [ ] **Step 6: Record and wait.** `docs/steps/04.2-arrival-simulator.md`.

### Task 05.1: Read Word documents

**Files:**
- Create: `src/three_way_match/reading.py`, `tests/test_reading.py`, `tests/fixtures/PKR-91061.docx`, `tests/fixtures/PO-2026-40030.pdf` (copied from dataset CASE_0004; MIT-licensed synthetic data)
- Modify: `pyproject.toml` (add `python-docx`)

**Interfaces:**
- Produces:
  - `class ReadResult(BaseModel)`: `route: Literal["docx","pdf_text","ocr"]`, `text: str` (paragraphs and table rows in document order; table rows written as cells joined by ` | `), `tables: list[list[list[str]]]`, `properties: dict[str, str]`, `pages: int`
  - `read_docx(path: Path) -> ReadResult`
  - `read_file(path: Path) -> ReadResult` dispatching on suffix (`.docx` now; `.pdf`, `.jpg`, `.png` in 05.2–05.3)

- [ ] **Step 1: Failing tests:**
  - `test_docx_tables_and_text`: on the fixture, `tables[2][0] == ['#', 'Part / SKU', 'Item Description', 'UOM', 'Qty Billed', 'Unit Price', 'Amount']`, `tables[2][1][1] == 'PKG-3091'`, `'Invoice #: PKR-91061' in text`, `'Customer PO Ref: PO-2026-90004' in text`, `route == "docx"`.
  - `test_merged_cells_are_not_repeated`: a docx built in the test with two merged cells containing `TOTAL` yields that row with `TOTAL` once.
- [ ] **Step 2:** FAIL. **Step 3:** `uv add python-docx`; walk the body in order (`doc.element.body` children: paragraphs and tables), drop a cell whose `_tc` is the same object as the previous cell's. **Step 4:** PASS.
- [ ] **Step 5:** `uv run python -m three_way_match.reading <a train docx of each role>` prints route, table count, first rows of each table.
- [ ] **Step 6: Record and wait.** `docs/steps/05.1-read-word.md`.

### Task 05.2: Read digital PDFs from the text layer

**Files:** Modify `src/three_way_match/reading.py`, `tests/test_reading.py`

**Interfaces:**
- Consumes: `crosscheck.text_layer(pdf_path) -> str` (01.8)
- Produces: `read_pdf(path: Path) -> ReadResult` with `route="pdf_text"` when the text layer has at least 50 non-space characters per page on average; otherwise delegates to `read_scan` (05.3). `tables` is empty for PDFs (row rejoining is the lanes' job, 06.2–06.4).

- [ ] **Step 1: Failing test** `test_pdf_text_layer`: on the fixture PDF, `route == "pdf_text"`, `'PO #: PO-2026-40030' in text`, `'Tax ID: 62-4481029' in text`, `pages == 1`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS.
- [ ] **Step 5:** run on one train digital PDF per role; print route, pages, first 25 lines.
- [ ] **Step 6: Record and wait.** `docs/steps/05.2-read-pdf-text.md`.

### Task 05.3: Read scans through Nemotron OCR

**Files:** Modify `src/three_way_match/reading.py`, `tests/test_reading.py`

**Interfaces:**
- Consumes: `render.render(pdf_path, out_dir) -> list[Path]`, `parse.parse_page(image, cache_dir) -> str`, `clean.clean(content) -> str`
- Produces:
  - `prepare_image(path: Path, out_dir: Path) -> Path`: `ImageOps.exif_transpose`, convert to RGB, `thumbnail((1664, 2048))`, save PNG named by the source file's SHA-256
  - `read_scan(path: Path) -> ReadResult` with `route="ocr"`: JPG/PNG → `prepare_image` → `parse_page`; scanned PDF → `render` → `parse_page` per page; text = cleaned pages joined by blank lines. Parse cache dir `data/cache/parsed/`.

- [ ] **Step 1: Failing tests** (OCR call monkeypatched):
  - `test_prepare_image_normalises`: an RGBA 4000 × 3000 PNG and a JPG with EXIF orientation 6 both come out RGB, within 1664 × 2048, upright (width/height swapped for orientation 6).
  - `test_pdf_without_text_layer_goes_to_ocr`: a blank PDF from `pdfium.PdfDocument.new()` read via `read_file` gives `route == "ocr"` and calls the OCR function once per page.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS.
- [ ] **Step 5:** with the real key, read one train JPG goods receipt, one PNG invoice and one scanned-PDF PO; print the cleaned text. Point out stamps and the handwritten dock note in the receipt output.
- [ ] **Step 6: Record and wait.** `docs/steps/05.3-read-scans.md`.

### Task 05.4: File properties

**Files:** Modify `src/three_way_match/reading.py`, `tests/test_reading.py`

**Interfaces:** Produces `file_properties(path: Path) -> dict[str, str]`: PDF metadata (`Producer`, `Creator`, `CreationDate`, `ModDate`), docx core properties (`author`, `last_modified_by`, `created`, `modified`), image EXIF `DateTime` and `Software` when present; empty values dropped. `read_file` fills `ReadResult.properties`.

- [ ] **Step 1: Failing test** `test_properties_by_format`: fixture PDF gives `Producer` containing `Quartz`; fixture docx gives `last_modified_by == "python-docx"`.
- [ ] **Step 2–4:** FAIL, implement, PASS.
- [ ] **Step 5:** print properties for one file of each format; the step record explains why these are signals, not fields, and that in this dataset they are generation artifacts.
- [ ] **Step 6: Record and wait.** `docs/steps/05.4-file-properties.md`.

### Task 05.5: Reading accuracy per format

**Files:** Create `scripts/reading_accuracy.py`, `src/three_way_match/evaluation.py`, `tests/test_evaluation.py`

**Interfaces:**
- Produces: `value_recall(text: str, truth: dict) -> tuple[int, int]`: of the ground-truth document's key values (document number, PO number, every line's SKU, quantity and unit price, and the total), how many appear in the text. Numbers match if equal as `Decimal` after stripping `$` and `,`.

- [ ] **Step 1: Failing test** `test_value_recall`: text containing `PKG-3091`, `8`, `$22.50` and the total but not one SKU gives the expected `(found, total)`.
- [ ] **Step 2–4:** FAIL, implement, PASS.
- [ ] **Step 5:** `uv run python scripts/reading_accuracy.py --per-format 10` over train documents (10 per render mode, 5 modes, about 30 OCR calls), printing a table: render mode, documents, value recall %, mean seconds per document, and the five values most often missed.
- [ ] **Step 6: Record and wait.** `docs/steps/05.5-reading-accuracy.md`. This ends Phase 5: update the notebook page (Global Constraints of `CLAUDE.md`) and run its `check.py`.

### Task 06.1: Shared lane pieces

**Files:**
- Create: `src/three_way_match/models.py`, `src/three_way_match/lanes/__init__.py`, `src/three_way_match/lanes/base.py`, `tests/test_models.py`, `tests/test_lane_base.py`
- Modify: `src/three_way_match/extract.py` (generalise; keep `extract()` working for Phase 1 callers)

**Interfaces:**
- Produces in `models.py`, field names matching the ground truth:
  - `Party`: `name: str`, `tax_id: str | None`
  - `POLine`: `sku`, `description`, `uom`, `qty: Decimal`, `unit_price: Decimal`, `line_total: Decimal`
  - `ReceiptLine`: `sku`, `description`, `uom`, `qty_ordered`, `qty_received`, `qty_accepted`, `qty_rejected: Decimal`, `condition: str | None`
  - `InvoiceLine`: same fields as `POLine`
  - `PurchaseOrder`: `po_number`, `order_date: date`, `vendor: Party`, `shipping_terms: str | None`, `lines: list[POLine]`, `subtotal`, `tax_rate`, `tax`, `freight`, `total: Decimal`
  - `GoodsReceipt`: `grn_number`, `po_number`, `received_date: date`, `lines: list[ReceiptLine]`, `handwritten_note: str | None`
  - `Invoice`: `invoice_number`, `po_number`, `grn_ref: str | None`, `invoice_date: date`, `due_date: date | None`, `vendor: Party`, `shipping_terms: str | None`, `lines: list[InvoiceLine]`, `subtotal`, `tax_rate`, `tax`, `freight`, `total: Decimal`
  - `parse_money(text: str) -> Decimal` and `parse_date(text: str) -> date`, used by model validators on string input
- Produces in `lanes/base.py`:
  - `Route = Literal["code", "llm_from_text", "llm_from_ocr"]`
  - `class Lane`: `role`, `model: type[BaseModel]`, `parse: Callable[[ReadResult], BaseModel | None]`, `prompt: str`, `validate: Callable[[BaseModel], list[str]]`
  - `class LaneResult(BaseModel)`: `document: dict | None`, `route: Route | None`, `problems: list[str]`, `needs_review: bool`
  - `run_lane(lane: Lane, read: ReadResult, chat=extract.chat) -> LaneResult`: if `read.route` is `docx` or `pdf_text`, try `lane.parse`; if it returns a document with no `validate` problems, route `code`. Otherwise LLM extraction on `read.text` (route `llm_from_text` or `llm_from_ocr`), then `validate`. Still failing → `needs_review=True` with the problems.
- Produces in `extract.py`: `extract_model(text: str, model: type[BaseModel], prompt: str, expected_rows: int | None = None, attempts: int = 2, chat: Chat = chat) -> BaseModel`, with the same retry behaviour as `extract()`; fewer lines than `expected_rows` is fed back like a validation error.
- Produces in `lanes/base.py`: `expected_rows(read: ReadResult) -> int | None`: for `docx`, data rows of tables whose header row contains `SKU`; for `pdf_text`, lines starting with a line number and a SKU (the `ROW_START` pattern in Task 06.2, defined in `base.py`); for `ocr`, `completeness.item_rows(read.text)`. `run_lane` passes it to `extract_model`.

- [ ] **Step 1: Failing tests:**
  - `test_parse_money_formats`: `$2,280.00`→2280.00, `$0.00`→0, `2,280.00`→2280.00, `-$5.00` and `($5.00)`→−5.00; `"abc"` and `""` raise `ValueError`.
  - `test_parse_date_formats`: `2026-09-15`, `09/20/2026`, `Sep 20, 2026`, `09-Oct-2026`, `Jul 06, 2026` → ISO dates; `"13/45/2026"` raises.
  - `test_models_accept_ground_truth`: each role's ground truth from a train case validates, after dropping keys the model doesn't define (the model's own keys are listed in the test).
  - `test_run_lane_code_route`, `test_run_lane_falls_back_to_llm`, `test_run_lane_needs_review`: with a stub lane and a scripted `chat`.
  - `test_expected_rows_per_route`: the docx fixture gives 3; a pdf_text `ReadResult` whose text has rows `1 PKG-3091 …`, `2 PKG-3025 …` (one wrapped over two lines) gives 2.
- [ ] **Step 2–4:** FAIL, implement, PASS.
- [ ] **Step 5:** run `scripts/explore_lanes.py` (new): validate the ground truth of 100 train cases through the three models and print counts accepted and the first rejection reason, proving the models fit the dataset before any parser exists.
- [ ] **Step 6: Record and wait.** `docs/steps/06.1-lane-pieces.md`.

### Task 06.2: Purchase order lane

**Files:** Create `src/three_way_match/lanes/po.py`, `tests/test_lane_po.py`, `scripts/lane_accuracy.py`

**Interfaces:**
- Consumes: `Lane`, `run_lane`, `ReadResult`, `PurchaseOrder`, `parse_money`, `parse_date`
- Produces: `PO_LANE: Lane`; `parse_po(read: ReadResult) -> PurchaseOrder | None`; `validate_po(po: PurchaseOrder) -> list[str]`; `LABELS: dict[str, list[str]]` (field → label regexes); in `evaluation.py`: `field_accuracy(doc: BaseModel, truth: dict) -> dict[str, bool]` comparing header fields, line count, and per-line sku, qty, unit_price, line_total, with dates and money normalised
- `scripts/lane_accuracy.py --role {purchase_order,goods_receipt,invoice} --per-format N` prints per render mode: documents, route counts (`code`, `llm_from_text`, `llm_from_ocr`), needs-review count, field accuracy %, and the worst three fields.

- [ ] **Step 1: Survey labels.** Print every distinct header label and line-table header seen in 40 train POs (20 docx, 20 digital PDF), across all 8 vendors; fill `LABELS` from what is printed.
- [ ] **Step 2: Failing tests:**
  - `test_parse_po_docx_fixture` and `test_parse_po_pdf_fixture` (the CASE_0004 PO PDF): `po_number == "PO-2026-40030"`, `vendor.tax_id == "62-4481029"`, 3 lines, first line `PKG-3091`, qty 8, unit price 22.50, total 3048.56.
  - `test_validate_po`: lines that don't sum to the subtotal, or subtotal + tax + freight ≠ total, each give one problem; a correct PO gives none. Tolerance 0.01.
- [ ] **Step 3: FAIL. Step 4:** implement. PDF line items: a row starts with a line number and a SKU and may wrap; rejoin it like this:

```python
# ROW_START lives in lanes/base.py (Task 06.1); ROW_END here.
ROW_START = re.compile(r"^(\d+)\s+([A-Z]{2,5}-\d{3,6})\s+(.*)$")
ROW_END = re.compile(r"(\S+)\s+(\d+(?:\.\d+)?)\s+\$?([\d,]+\.\d{2})\s+\$?([\d,]+\.\d{2})$")
# Walk text lines: on ROW_START begin a row; append following lines to its description
# until a line (or the joined text) matches ROW_END, which gives uom, qty, unit price, extended.
```

  Adjust the SKU pattern if Step 1's survey shows other shapes.
- [ ] **Step 5:** PASS.
- [ ] **Step 6:** `uv run python scripts/lane_accuracy.py --role purchase_order --per-format 10` (docx, digital PDF, scanned PDF, JPG, PNG). Paste the table.
- [ ] **Step 7: Record and wait.** `docs/steps/06.2-po-lane.md`.

### Task 06.3: Goods receipt lane

**Files:** Create `src/three_way_match/lanes/receipt.py`, `tests/test_lane_receipt.py`

**Interfaces:** Produces `RECEIPT_LANE`, `parse_receipt(read) -> GoodsReceipt | None`, `validate_receipt(grn) -> list[str]`, `LABELS`.

- [ ] **Step 1:** survey labels in 40 train receipts (docx and digital PDF).
- [ ] **Step 2: Failing tests:** a parser test on one train receipt copied into `tests/fixtures/` (docx) asserting GRN number, PO number and each line's ordered / received / accepted / rejected; `test_validate_receipt`: accepted + rejected ≠ received on any line gives a problem naming the SKU; a line without a SKU gives a problem.
- [ ] **Step 3–5:** FAIL, implement, PASS.
- [ ] **Step 6:** `scripts/lane_accuracy.py --role goods_receipt --per-format 10`. The record points out how the handwritten dock note and stamps fare on scans.
- [ ] **Step 7: Record and wait.** `docs/steps/06.3-receipt-lane.md`.

### Task 06.4: Invoice lane

**Files:** Create `src/three_way_match/lanes/invoice.py`, `tests/test_lane_invoice.py`

**Interfaces:** Produces `INVOICE_LANE`, `parse_invoice(read) -> Invoice | None`, `validate_invoice(inv) -> list[str]` (required fields present, PO reference present, vendor tax ID present), `invoice_findings(inv) -> list[str]` (line total ≠ qty × price; subtotal ≠ sum of lines; subtotal + tax + freight ≠ total; tolerance 0.01). Findings are **not** problems: they never send an invoice to review.

- [ ] **Step 1:** survey labels in 40 train invoices across the four `template_style`s.
- [ ] **Step 2: Failing tests:**
  - `test_parse_invoice_docx_fixture`: `invoice_number == "PKR-91061"`, `po_number == "PO-2026-90004"`, `grn_ref == "GRN-80049"`, 3 lines, `total == Decimal("3048.56")`.
  - `test_math_error_is_a_finding_not_a_problem`: an invoice whose line total is wrong passes `validate_invoice` and appears in `invoice_findings`.
- [ ] **Step 3–5:** FAIL, implement, PASS.
- [ ] **Step 6:** `scripts/lane_accuracy.py --role invoice --per-format 10`, plus field accuracy split by `template_style`.
- [ ] **Step 7: Record and wait.** `docs/steps/06.4-invoice-lane.md`.

### Task 06.5: One vendor profile on the invoice lane

**Files:** Create `src/three_way_match/profiles.py`, `tests/test_profiles.py`; modify `lanes/invoice.py`

**Interfaces:** Produces `class Profile(BaseModel)`: `template_style: str`, `labels: dict[str, list[str]]`, `examples: list[str]`; `PROFILES: dict[str, Profile]`; `profile_for(read: ReadResult) -> Profile | None` (identified by a distinctive phrase found in Step 1); the invoice lane merges a profile's labels into the parser and its examples into the LLM prompt.

- [ ] **Step 1:** from 06.4's numbers, pick the `template_style` with the lowest accuracy; print what distinguishes its documents.
- [ ] **Step 2: Failing tests:** `profile_for` picks that profile for one of its documents and `None` for another template; the prompt with a profile contains its examples.
- [ ] **Step 3–5:** FAIL, implement, PASS.
- [ ] **Step 6:** run `lane_accuracy.py --role invoice` on that template's train documents with and without the profile (`--no-profiles`); paste both tables side by side.
- [ ] **Step 7: Record and wait.** `docs/steps/06.5-vendor-profile.md`. This ends Phase 6: update the notebook page and run its `check.py`; then write the Phase 7 plan.
