# Three-Way Match Agent on the DevLCodes dataset: design

Date: 2026-11-28. Status: draft for approval (design review done; four gaps settled as Claude's calls, see Timing, duplicates, unlinked invoices and scoring). Updated the same day: three type-specific lanes starting at arrival, and code-first extraction with an LLM fallback. Supersedes the step plan in [2026-11-05-three-way-match-rebuild-design.md](2026-11-05-three-way-match-rebuild-design.md) from Phase 3 onward; that document's step protocol, constraints and calls still apply unless changed here.

## Intent

Rebuild the three-way match agent around the owner's own dataset, [DevLCodes/three-way-matching-dataset](https://huggingface.co/datasets/DevLCodes/three-way-matching-dataset), as a **production-style pipeline**: purchase orders, goods receipts and invoices arrive separately and at different times, each moves through its own queues, the system tracks which documents belong together, rules decide the verdict, an agent investigates anything flagged or suspicious, and a person approves every case.

The owner wants to understand every component and execution step. Claude writes the code; each step runs in front of the owner, shows real output with a short explanation, and waits for a go-ahead.

## Why the dataset changes the build

| Northwind (Phases 1–2) | DevLCodes dataset |
|---|---|
| One PDF per document, all digital | Every packet mixes Word, digital PDF, scanned PDF and JPG/PNG scans with skew, stamps and handwriting |
| Lines identified by product name | Lines carry a **SKU**; invoice descriptions are deliberately reworded |
| No tax, freight, vendor IDs or received/accepted quantities | All present, plus shipping terms and dock notes |
| No answer key | Ground truth for every field and one of **11 verdicts** under a stated tolerance policy |
| Missing documents were accidents of the data | Missing receipts and duplicate invoices are deliberate scenarios |

The dataset has 2,500 cases (2,000 train, 500 test) and 7,500 documents across 13 scenarios. Its tolerance policy: freight within $15.00 or total variance within 1% is approved within tolerance; properly billed partial deliveries are approved; missing receipts are held; duplicate invoices are rejected.

## Goals

- Documents enter one at a time, on production-style timelines, never as a ready-made packet.
- One Postgres queue per stage. **Three type-specific lanes start at arrival**, routed by the channel the file came from: `read_po` → `extract_po` → `validate_po`, `read_receipt` → `extract_receipt` → `validate_receipt`, `read_invoice` → `extract_invoice` → `validate_invoice`. They converge on `link` → `match` → `investigate` → `approve`.
- **Code first, model only when needed:** Word files and digital PDFs are read without OCR, and their fields are parsed by code; the LLM is the fallback when the code parser's result fails validation. Only scans go through OCR.
- Each lane has its own prompt, schema, validators, tests and accuracy score, and can be tuned per source system without touching the other two.
- Every document format is read by the cheapest accurate route: Word from its own tables and text, digital PDF from its text layer, scans with Nemotron OCR.
- Validated documents are linked into cases by PO number; incomplete cases wait, then proceed with what they have.
- Deterministic rules give each case one of the dataset's 11 verdicts and raise suspicious signals.
- An agent investigates every case that is not a clean approval and proposes a verdict with cited evidence.
- A person approves every case.
- Measured on the 500 test cases: verdict accuracy against `tolerance_verdict`, field accuracy against the ground truth.
- The existing `three-way-match` repo is reworked, keeping its history and step records. The notebook design page is updated to match.

## Non-goals

- Paying invoices or writing to a real ERP. The outcome is recorded in an `outcomes` table.
- Multi-currency, tax-rule engines, credit notes.
- Approval without a person.
- Keeping Northwind support. Phases 1–2 stay in history and step records as the starting point.

## Anti-goals (failure even if it works)

- An LLM's output approving or clearing a case.
- A document silently lost or processed twice because a step crashed between two writes.
- A score reported on the training cases as if it were the test score.
- Steps built in bulk so the owner sees only a finished system.

## Decided by the owner

- Use the owner's Hugging Face dataset.
- Documents arrive on different timelines, as in production.
- Separate queues per stage, in Postgres.
- **Three type-specific lanes** (purchase order, goods receipt, invoice), because in production each type comes from a different system and is tuned separately. The lanes **start at arrival**: the channel already says which type a file is, so nothing waits on a shared stage. Reading code is shared; the queues are not. The lanes converge at linking.
- **Code-first extraction:** read fields with code wherever the file format allows (Word, digital PDF); use the LLM as a fallback when code can't produce a valid document, and OCR only for scans.
- Documents that fail validation, and cases that don't match, go to human approval.
- **Approach A:** rules decide the match; the agent investigates flagged and suspicious cases. The agent sends cases for human approval and can explain a flag but never clear one.
- Rework the existing repo onto the dataset.
- Same learning protocol: small steps, real output, a step record, wait after each step.

## Approaches considered

**Who decides the verdict**

| Approach | Trade-off | Picked |
|---|---|---|
| A. Rules match, agent investigates | Clean cases cost nothing, same answer every time, auditable; agent's job is narrower | **Yes** (owner) |
| B. Agent matches every case | Flexible with messy documents; slower, costlier, and non-repeatable (seen in step 01.9: 14 vs 25 lines on the same input) | No |

**Where the queues live**

| Approach | Trade-off | Picked |
|---|---|---|
| Postgres queues (pgmq) in the same database as the state | A state change and its next job commit in one transaction (no dual-write problem); one system; free on Supabase; thousands of jobs a minute is ample | **Yes** (owner) |
| Separate broker (Pub/Sub, SQS, Redis, Kafka) | Higher throughput and fan-out; needs an outbox to avoid lost or duplicate jobs; another service to run | No |

**Pipeline shape**

| Approach | Trade-off | Picked |
|---|---|---|
| One pipeline, type logic inside shared stages | Fewest queues; but tuning one type risks the others, and one backlog stalls all three | No |
| Fully separate pipelines per type, OCR included | Maximum isolation; but OCR depends on file format, not type, so it would be written three times, and the lanes must still meet to link | No |
| Shared OCR queue, then three lanes for extraction and validation | OCR code written once; but a backlog of scanned invoices delays POs and receipts at the shared stage | No (first draft) |
| **Three lanes from arrival (read → extract → validate each), shared reading code, converging at linking** | The channel already gives the type, so each lane is isolated end to end; reading code is still written once | **Yes** (owner) |

**How fields are extracted**

| Approach | Trade-off | Picked |
|---|---|---|
| OCR and LLM for every document | One route, simplest; but pays for OCR on files that already carry their text (58% of the dataset) and for an LLM call on tables code can read exactly | No |
| **Code first, LLM fallback, OCR only for scans** | Word tables and PDF text layers are read exactly, fast and free; a code parser breaks on a template it hasn't seen, so validation catches that and falls back to the LLM; fallback rate is measured per lane | **Yes** (owner) |

**Where to build**

| Approach | Trade-off | Picked |
|---|---|---|
| Rework `three-way-match` | Keeps history, step records, local Supabase, and reusable parts (render, parse, clean, retry, completeness check) | **Yes** (owner) |
| New repo | Clean slate, but loses the record of how the design evolved | No |

## Architecture

```mermaid
flowchart TB
    SIM["Arrival simulator<br/>replays dataset cases on staggered timelines"] --> UP["Upload API<br/>stores the file, records the document; channel sets the role"]

    UP -- "ERP → purchase order" --> QP0[["read_po"]]
    UP -- "warehouse → goods receipt" --> QR0[["read_receipt"]]
    UP -- "AP inbox → invoice" --> QI0[["read_invoice"]]

    subgraph lanePO["Purchase order lane"]
        QP0 --> RP["Read<br/>Word: tables + text · PDF: text layer<br/>scan: Nemotron OCR"] --> QP1[["extract_po"]] --> EP["Extract<br/>code parser first · LLM fallback"] --> QP2[["validate_po"]] --> VP["Validate PO<br/>lines add up to subtotal, tax, total"]
    end
    subgraph laneGRN["Goods receipt lane"]
        QR0 --> RR["Read<br/>same reading code"] --> QR1[["extract_receipt"]] --> ER["Extract<br/>code parser first · LLM fallback"] --> QR2[["validate_receipt"]] --> VR["Validate receipt<br/>accepted + rejected = received"]
    end
    subgraph laneINV["Invoice lane"]
        QI0 --> RI["Read<br/>same reading code"] --> QI1[["extract_invoice"]] --> EI["Extract<br/>code parser first · LLM fallback<br/>vendor profiles"] --> QI2[["validate_invoice"]] --> VI["Validate invoice<br/>required fields, PO ref, vendor tax ID<br/>(math errors become findings)"]
    end

    VP & VR & VI -- passes --> Q3[["queue: link"]]
    VP & VR & VI -- "fails after LLM fallback" --> Q6
    Q3 --> LINK["Link worker<br/>joins by PO number · wait limits · duplicates · unlinked invoices"]
    LINK -- "case complete or wait limit passed" --> Q4[["queue: match"]]
    Q4 --> RULES["Rules worker<br/>SKU match · tolerance policy · 11 verdicts · suspicious signals"]
    RULES -- "clean approval" --> Q6[["queue: approve"]]
    RULES -- "hold, reject or suspicious" --> Q5[["queue: investigate"]]
    Q5 --> AGENT["Agent<br/>read-only tools · proposal with cited evidence"]
    AGENT --> Q6
    Q6 --> HUMAN["Human approval<br/>review UI"]
    HUMAN --> OUT[("outcomes")]

    classDef queue fill:#f8ead2,stroke:#d7932a,color:#1c2530
    classDef worker fill:#d8eeea,stroke:#2a9d8f,color:#1c2530
    classDef person fill:#ffffff,stroke:#586473,color:#1c2530
    class QP0,QP1,QP2,QR0,QR1,QR2,QI0,QI1,QI2,Q3,Q4,Q5,Q6 queue
    class RP,EP,VP,RR,ER,VR,RI,EI,VI,LINK,RULES,AGENT worker
    class HUMAN person
```

Every worker reads and writes **Supabase**: files in Storage; documents, cases, events, signals, agent runs and approvals in Postgres. Orange boxes are queues, green boxes are workers. Each worker takes a job from its queue, does one thing, and in **one transaction** saves its result and puts the next job on the next queue.

## Arrival on production timelines

In production the three documents come from different places at different times: the PO from the ERP when it is raised, the goods receipt from the warehouse when goods are counted at the dock, the invoice from the vendor by email, sometimes before the goods arrive.

The **arrival simulator** turns each dataset case into separate arrival events on a simulated clock and sends them to the upload API one by one:

| Document | Arrives | Channel (sets the role) |
|---|---|---|
| Purchase order | Day 0 | ERP |
| Goods receipt | Day 3 to 6 | Warehouse |
| Invoice | Day 2 to 8 (sometimes before the receipt) | AP inbox |
| Duplicate invoice | 5 to 15 days after the first | AP inbox |
| Missing receipt (scenario) | Never | |

```mermaid
sequenceDiagram
    participant ERP
    participant WH as Warehouse
    participant AP as AP inbox
    participant P as Pipeline
    ERP->>P: Day 0 · PO-2026-40030 (pdf)
    Note over P: case PO-2026-40030 opened, waiting
    AP->>P: Day 2 · invoice PKR-91061 (docx), cites PO-2026-40030
    Note over P: linked, still waiting for receipt
    WH->>P: Day 4 · GRN-80049 (jpg), cites PO-2026-40030
    Note over P: case complete → match
    AP->>P: Day 14 · second invoice, same PO and GRN
    Note over P: possible duplicate → flagged
```

The simulator uses a simulated clock so a 15-day timeline replays in seconds, and a seed so every run is repeatable. Timelines are the builder's to tune; the table is the starting point.

## The three lanes

The channel a file arrives on (ERP, warehouse, AP inbox) already gives its type, so each lane starts at arrival and runs three queues: **read**, **extract**, **validate**. The reading code depends only on the file's format and is shared by all three lanes; the queues are separate, so a backlog of scanned invoices never delays purchase orders. Extraction and validation are separate queues so a changed validation rule can be re-run over stored extractions without new LLM calls.

**Code first, model only when needed.** Each step uses the cheapest route that is exact:

```mermaid
flowchart LR
    F{file format} -- "Word (33%)" --> W["tables + text<br/>from the file"]
    F -- "digital PDF (25%)" --> T["PDF text layer"]
    F -- "scan: JPG, PNG,<br/>scanned PDF (42%)" --> O["Nemotron OCR"]
    W & T --> C["code parser<br/>(lane's labels and table headers,<br/>source profile)"]
    C --> V1{validates?}
    V1 -- yes --> OK([validated document])
    V1 -- no --> L["LLM extraction<br/>with retry and completeness check"]
    O --> L
    L --> V2{validates?}
    V2 -- yes --> OK
    V2 -- no --> HR([human review])
```

- **Word:** the file's own tables and paragraphs (`python-docx`). In the dataset, line items are a real table (`Part / SKU · Item Description · UOM · Qty Billed · Unit Price · Amount`) and header fields are labelled (`Invoice #: PKR-91061`, `Customer PO Ref: PO-2026-90004`), so a code parser reads them exactly.
- **Digital PDF:** the text layer carries every field (`PO #: PO-2026-40030`, `1 PKG-3091 … EA 8 $22.50 $180.00`). Table rows wrap across lines, so the parser rejoins them; if it can't, the LLM reads the text layer, which still avoids OCR.
- **Scans:** only pixels, so Nemotron OCR, then the LLM.
- Every document records which route produced it (`code`, `llm_from_text`, `llm_from_ocr`), so each lane's scorecard shows its fallback rate and accuracy per route.

**File properties are signals, not fields.** PDF producer and dates, and Word author and modified date, carry no invoice fields. They are kept with the document and can raise a suspicious signal (for example a PDF modified after its invoice date). In this synthetic dataset they are generation artifacts (`macOS Quartz PDFContext`, `python-docx`), so the signal is built but not scored.

| | Purchase order lane | Goods receipt lane | Invoice lane |
|---|---|---|---|
| Comes from (production) | Your ERP | Your warehouse system | Vendors, by email or portal |
| Model | `PurchaseOrder` | `GoodsReceipt` | `Invoice` |
| Prompt focus | PO number, vendor and tax ID, shipping terms, SKU lines with agreed prices, tax rate, freight | GRN and PO numbers, per-SKU ordered / received / accepted / rejected, condition, dock notes and stamps | Invoice number, PO and GRN references, vendor and tax ID, SKU lines, tax, freight, total |
| Validation in code | Line totals = qty × price; subtotal + tax + freight = total | accepted + rejected = received for every line; every line has a SKU | Same arithmetic as the PO; PO reference present; vendor tax ID present. (Wrong arithmetic is recorded as a finding for the rules, not a validation failure: a vendor's math error is a real-world verdict, `REJECT_INVOICE_MATH_ERROR`.) |
| Code parser reads | PO number, vendor block, line table (`Item / SKU · Description · UOM · Qty Ord · Unit Price · Extended`), totals | GRN and PO numbers, line table with ordered / received / accepted / rejected | Invoice number, PO and GRN refs, vendor block, line table, totals table |
| Completeness check | Item rows in the source table vs extracted lines (step 01.9) | Same | Same |
| Scored on | Field accuracy, PO documents | Field accuracy, receipt documents | Field accuracy, invoice documents |

**Source profiles.** Tuning for a particular ERP, warehouse system or vendor template lives inside a lane as a small profile, not as another pipeline: a few lines of configuration (where the numbers sit, column names such as `Qty Ord`, date format) and optional worked examples that are added to that lane's prompt. Ten source systems are ten profiles in one lane. The dataset's vendors use distinct invoice templates (`template_style`), so profiles can be tried and measured on the invoice lane.

**Structured sources later.** In many companies POs and receipts arrive as records from the ERP and warehouse systems through an API, not as files. A lane can then accept a structured record and skip OCR and extraction, without changing the other lanes. This build reads all three as files, because that is what the dataset provides.

## Reading each format

| Format (dataset share) | Read | Extract | Check |
|---|---|---|---|
| Word `.docx` (33%) | Tables and paragraphs from the file | Code parser; LLM fallback | Exact text, nothing to cross-check |
| Digital PDF (25%) | PDF text layer | Code parser; LLM fallback | Code-parsed amounts are the text layer itself |
| Scanned PDF (7%) | Render pages → Nemotron OCR | LLM | Completeness check |
| JPG / PNG scan (35%) | Image straight to Nemotron OCR (resized to its limit) | LLM | Completeness check; skew, stamps and handwriting measured in the reading-accuracy step |

Rendering, OCR, cleaning, the LLM retry and the completeness check exist from Phase 1 and are reused. The step 01.8 text-layer cross-check is kept for digital PDFs that fall back to OCR.
## Data model

```mermaid
erDiagram
    documents ||--o{ document_events : "history"
    cases ||--o{ documents : "links"
    cases ||--o{ case_events : "history"
    cases ||--o{ signals : "flags"
    cases ||--o{ agent_runs : "investigations"
    agent_runs ||--o{ tool_calls : "steps"
    cases ||--o{ approvals : "decisions"
    cases ||--o| outcomes : "result"

    documents {
        uuid id
        text role "purchase_order | goods_receipt | invoice"
        text channel
        text sha256 "unique"
        text storage_path
        text format
        text state
        text po_ref "PO number printed on it"
        jsonb extraction
        uuid case_id
    }
    cases {
        uuid id
        text po_number "unique"
        text state
        text verdict
        timestamptz due_at "wait limit"
    }
    signals {
        text code
        text severity
        jsonb evidence
    }
    approvals {
        text decision
        text approver
        text action_hash
    }
```

Extracted documents (Pydantic models, replacing Phase 1's `Document`):

| Model | Key fields |
|---|---|
| `PurchaseOrder` | po_number, order_date, vendor (name, tax_id), shipping_terms, lines (sku, description, uom, qty, unit_price, line_total), subtotal, tax_rate, tax, freight, total |
| `GoodsReceipt` | grn_number, po_number, received_date, lines (sku, qty_ordered, qty_received, qty_accepted, qty_rejected, condition), handwritten_note |
| `Invoice` | invoice_number, po_number, grn_ref, invoice_date, vendor (name, tax_id), shipping_terms, lines (sku, description, qty, unit_price, line_total), subtotal, tax, freight, total |

Money is `Decimal`; extra fields are refused; `document_events` and `case_events` are append-only.

## Document lifecycle

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> READ: ocr worker
    READ --> VALIDATED: extract + validate pass
    READ --> NEEDS_REVIEW: validation or completeness fails after retry
    VALIDATED --> LINKED: link worker finds or opens a case
    NEEDS_REVIEW --> VALIDATED: person corrects fields
    NEEDS_REVIEW --> DISCARDED: person rejects document
    LINKED --> [*]
```

Re-sending a file already seen (same SHA-256) is recognised and does nothing.

## Case lifecycle

```mermaid
stateDiagram-v2
    [*] --> COLLECTING: first document links
    COLLECTING --> READY: PO + receipt + invoice present
    COLLECTING --> READY: wait limit passed, invoice present (missing receipt flagged)
    COLLECTING --> AWAITING_INVOICE: wait limit passed, no invoice
    AWAITING_INVOICE --> READY: invoice links
    READY --> CLEAN: rules approve, no signals
    READY --> FLAGGED: hold, reject or suspicious signal
    FLAGGED --> INVESTIGATING
    INVESTIGATING --> AWAITING_APPROVAL: agent proposal or step limit
    CLEAN --> AWAITING_APPROVAL
    AWAITING_APPROVAL --> CLOSED: person approves or rejects
    AWAITING_APPROVAL --> FLAGGED: person sends back
    CLOSED --> FLAGGED: late duplicate invoice arrives
```

- A case is keyed on its **PO number**. The PO itself, and the receipt and invoice through the PO number they print, link to it, in any order.
- The **wait limit** starts when the case opens (Claude's call: 10 simulated days). When it passes without a receipt, the case goes to `READY` and the rules give `HOLD_MISSING_RECEIPT`.
- An invoice whose PO number matches no case waits the same limit, then opens its own case flagged `unlinked_invoice` (the dataset's `wrong_po_or_vendor_mismatch` invoices do this). The agent can search for the real PO by vendor, amount and GRN reference.
- A second invoice on a case, even after it closed, flags `possible_duplicate`.

## Timing, duplicates, unlinked invoices and scoring

These four rules close gaps a design review found. All are Claude's calls.

**1. The simulated clock waits for the pipeline.** The clock is event-driven: it moves to the next arrival or timer only when every queue is empty. A receipt still waiting for OCR can therefore never be mistaken for a missing one, and slow OCR (the NVIDIA rate limit) never changes a verdict. In production the wait limit runs on real time, measured from when the case opens, and the ops page shows queue age so a backlog is visible.

**2. A PO and receipt with no invoice is a normal open order.** When the wait limit passes on a case that has a PO and receipt but no invoice, the case moves to `AWAITING_INVOICE` and gets no verdict: goods received and not yet billed is not an exception. It stays open until an invoice links or a person closes it.

**3. Wrong-PO invoices.** An invoice whose PO number matches no case opens its own case flagged `unlinked_invoice`, and the rules give it `REJECT_DOCUMENT_MISMATCH`. The agent uses `find_purchase_orders` (vendor, amount, GRN reference) to point the person at the likely real PO; the person can link it, which records the match but keeps the rejection, because the invoice as issued cites the wrong PO.

**4. Duplicates are judged per invoice.** Each invoice gets its own outcome. A first invoice that was approved stays approved. A later invoice for the same PO and GRN reopens the case (`CLOSED → FLAGGED`) only to judge the newcomer, which gets `REJECT_DUPLICATE_INVOICE`. This follows the dataset's recommended action: approve the primary, block the duplicate.

**Scoring against the dataset.** The simulator records each file's dataset `case_id` as metadata that pipeline logic never reads. The scorecard maps every pipeline case back through its documents:

| Dataset case | Pipeline verdict that is scored |
|---|---|
| Normal (one invoice) | The verdict of the case holding the invoice |
| Wrong PO | The verdict of the `unlinked_invoice` case (`REJECT_DOCUMENT_MISMATCH`); the PO's `AWAITING_INVOICE` case is not scored |
| Duplicate invoice | `REJECT_DUPLICATE_INVOICE` if the second invoice got it and the first was not rejected |
| Missing receipt | The verdict after the wait limit (`HOLD_MISSING_RECEIPT`) |

**Who approves during evaluation.** In the 500-case run (13.1), a scripted approver accepts every case as proposed, so the run is unattended. The scorecard measures the system, not a person: the **rules' verdict** against `tolerance_verdict`, and separately the **agent's proposed verdict** on flagged cases. Human decisions are never scored. Outside evaluation, a real person approves every case.

## Matching rules and verdicts

Lines are joined by **SKU**. The rules compute every finding, then pick one verdict by precedence:

```mermaid
flowchart TD
    r_s([case READY]) --> r_d{second invoice<br/>same PO + GRN?}
    r_d -- yes --> v_1[REJECT_DUPLICATE_INVOICE]
    r_d -- no --> r_m{invoice PO ref or<br/>vendor tax ID differs?}
    r_m -- yes --> v_2[REJECT_DOCUMENT_MISMATCH]
    r_m -- no --> r_r{receipt present?}
    r_r -- no --> v_3[HOLD_MISSING_RECEIPT]
    r_r -- yes --> r_a{qty × price = line total<br/>and lines + tax + freight = total?}
    r_a -- no --> v_4[REJECT_INVOICE_MATH_ERROR]
    r_a -- yes --> r_u{every invoiced SKU<br/>on the PO?}
    r_u -- no --> v_5[HOLD_UNORDERED_ITEM]
    r_u -- yes --> r_p{unit prices<br/>match the PO?}
    r_p -- no --> v_6[HOLD_PRICE_VARIANCE]
    r_p -- yes --> r_q{billed qty ≤ accepted qty?}
    r_q -- "no, units rejected at dock" --> v_7[HOLD_QUALITY_REJECTION]
    r_q -- "no, more than received" --> v_8[HOLD_QUANTITY_VARIANCE]
    r_q -- yes --> r_f{unapproved freight<br/>or surcharge?}
    r_f -- "yes, within $15 or 1%" --> v_9[APPROVED_WITHIN_TOLERANCE]
    r_f -- "yes, over" --> v_6
    r_f -- no --> r_pd{billed less than ordered,<br/>equal to received?}
    r_pd -- yes --> v_10[APPROVED_PARTIAL_DELIVERY]
    r_pd -- no --> v_11[APPROVED]
```

The order above is the starting precedence. The builder confirms it against the 2,000 training cases' ground truth: run the rules on **ground-truth fields** (no reading involved) and adjust until they agree on every training case. Any case that still disagrees is recorded with its reason.

**Suspicious signals** (raised by code, stored in `signals` with evidence): `possible_duplicate`, `po_ref_mismatch`, `vendor_tax_id_mismatch`, `unlinked_invoice`, `unordered_sku`, `parse_dropped_amount` (text-layer cross-check), `extraction_incomplete`.

## The agent

Runs only on `FLAGGED` cases, one case at a time, with at most 8 tool calls and a token budget; hitting a limit hands the case on with what it found.

| Tool (read-only) | Purpose |
|---|---|
| `get_case`, `get_documents` | The case, its documents, extracted fields, signals and rule findings |
| `get_document_text`, `get_pdf_text_layer` | The raw evidence |
| `reread_page` | Repeat OCR on a page at higher resolution |
| `find_purchase_orders` | Search POs by vendor, amount or GRN reference (for unlinked invoices) |
| `rerun_rules` | Re-run the rules with a corrected field, accepted only if a second source supports it |

Output is a validated `Proposal`: root cause, cited evidence (each citation checked to exist in the case data), proposed verdict, confidence. The proposal is shown to the person; it never changes the rules' verdict by itself. LangGraph is used for this loop only.

## Human approval

A server-rendered review page (FastAPI, Jinja2, HTMX, same service):

- **Clean cases:** a batch list with one-click approval.
- **Flagged cases:** the documents side by side, the rules' findings, signals, the agent's proposal and evidence, and which route (code or LLM) produced each document.
- **Needs-review documents:** extracted fields next to the original file, editable.

An approval stores the approver, the decision and a hash of the exact action; a changed action needs a new approval. The result goes to `outcomes`.

## Measuring it

| Measure | On | Method |
|---|---|---|
| Rules correctness | 2,000 train cases | Rules on ground-truth fields vs `tolerance_verdict` (target: all agree, or each disagreement explained) |
| Field accuracy | Train sample during building; 500 test at the end | Extracted fields vs ground truth, **per lane**, per field, per format and **per route** (code, LLM from text, LLM from OCR) |
| Fallback rate | Same | Share of Word and digital-PDF documents per lane that needed the LLM |
| Verdict accuracy end to end | 500 test cases, once, at the end | Full pipeline from files vs `tolerance_verdict`, with a confusion matrix |
| Agent root cause | Flagged test cases | Proposal's cause vs the case's `primary_discrepancy_type` |

The test split is never used for tuning.

## Build plan

Phases 0–2 and step 03.1 are done and stay as they are. The new phases replace the old Phases 3–11. Steps follow the same protocol: announce, build, run, show real output, record, commit and push, wait.

| Phase | Steps |
|---|---|
| **4 · Dataset** | 4.1 download the dataset and explore one case of each scenario · 4.2 arrival simulator: timelines for every case, printed as a schedule |
| **5 · Reading every format** | 5.1 Word: tables and paragraphs from the file · 5.2 digital PDF: text layer, rows rejoined · 5.3 scans (JPG, PNG, scanned PDF) through Nemotron OCR · 5.4 file properties kept and shown · 5.5 reading accuracy per format on a train sample |
| **6 · The three lanes** | 6.1 the shared lane pieces: models, the code-first chain (parser → LLM fallback → human review), route recorded per document · 6.2 purchase order lane: code parser, LLM prompt, validators, accuracy and fallback rate on a train sample · 6.3 goods receipt lane: same · 6.4 invoice lane: same · 6.5 one vendor profile on the invoice lane, measured against the lane without it |
| **7 · Database and queues** | 7.1 migrations: documents, cases, events (append-only) · 7.2 the queues (nine lane queues, then `link`, `match`, `investigate`, `approve`); a job's life on a queue · 7.3 worker: idempotent handling, retries, dead-letter queue · 7.4 validation failure routed to human review |
| **8 · Tracking** | 8.1 link by PO number, in any arrival order · 8.2 wait limits on the simulated clock · 8.3 duplicates and unlinked invoices |
| **9 · Rules** | 9.1 SKU matching and findings · 9.2 tolerance policy and the 11 verdicts · 9.3 suspicious signals · 9.4 rules on ground-truth fields for all 2,000 train cases |
| **10 · Agent** | 10.1 one tool call through LangGraph on the NVIDIA model · 10.2 the read-only tools, one at a time · 10.3 the loop, `Proposal` and evidence check · 10.4 agent root cause on flagged train cases |
| **11 · Human approval** | 11.1 review pages · 11.2 approve or reject with an action hash · 11.3 outcomes recorded |
| **12 · API and observability** | 12.1 upload API as the entry point · 12.2 one trace per case, structured logs · 12.3 ops page: queue depths, oldest job, cases by state |
| **13 · End to end** | 13.1 replay all 500 test cases on timelines through the full pipeline · 13.2 scorecard: verdict and field accuracy, confusion matrix, cost per case |
| **14 · Production** | 14.1 accounts (Google Cloud, Supabase staging and production, Langfuse) · 14.2 deploy to Cloud Run with migrations, secrets and the drain cron · 14.3 smoke test in the cloud · 14.4 evals in CI · 14.5 production tests: load, failure drills, injection suite |

`scripts/progress.py` reads this plan once it is approved, and the progress page shows Phases 1–2 as done on Northwind and superseded.

## Constraints

- Only `NVIDIA_API_KEY` exists today; cloud accounts come at Phase 14.
- NVIDIA hosted endpoints are a trial for evaluation; parser and LLM stay behind interfaces.
- The NVIDIA trial allows about 40 requests a minute. With code-first extraction, only the ~42% scanned documents need OCR, and LLM calls are needed for scans plus any fallbacks: for 1,500 test documents, roughly 630+ OCR calls and 630+ extraction calls, so the full test run (13.1) takes about 30–40 minutes and must respect the rate limit. Parse and extraction results are cached by file hash so each document is paid for once.
- The dataset is about 1.2 GB; it is downloaded to `data/` (git-ignored), never committed.
- Secrets never go in the repo, prompts, traces or step records.
- Free tiers only; a budget alert at Phase 14.

## Claude's calls (owner can override)

- Document role comes from the arrival channel (ERP, warehouse, AP inbox); validation confirms the content matches the role.
- Wait limit: 10 simulated days from when a case opens.
- Simulated clock with a fixed seed for repeatable replays.
- Word files are read with `python-docx`, not converted to images; digital PDFs from the text layer with `pypdfium2`.
- Lanes start at arrival with a read queue each; there is no shared OCR queue.
- Code parsers are per lane, driven by the lane's labels and table headers; a vendor or source profile can add more.
- Extraction and validation are separate queues within each lane, so validation rules can be re-run without new LLM calls.
- A vendor's arithmetic error is recorded as a finding for the rules, not a validation failure, so it reaches the `REJECT_INVOICE_MATH_ERROR` verdict instead of the human-review queue for unreadable documents.
- Source profiles are configuration plus optional examples inside a lane.
- Phases renumbered from 4 so Phase 0–2 and step 03.1 records keep their numbers.
- The notebook page is updated at the end of each phase, as before.

## Open questions (owner will answer later)

Carried over from the first design:
- **Production "done":** must the pipeline pass release gates (for example a minimum verdict accuracy on the test split), or is reporting the scores enough? Needed before Phase 14.
- **Alert destination:** email or Slack. Needed before Phase 12.

## Left to the builder

- Module layout, function names and tests.
- Exact timeline distributions within the ranges above.
- The precedence order details, confirmed against training ground truth.
- Which sample sizes to use for train-sample accuracy steps, within the rate limit.
