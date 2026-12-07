# The Barge Bill

### Contract Intelligence & Financial Reconciliation Platform

Know what we owe. Know what we can recover.

**Developed by Sudhakar Reddy Gavini**

[Live Application](https://barge-bill-audit.streamlit.app/) | [Source Code](https://github.com/sudhakarreddy77/barge-bill)

## 1. Executive Summary

The Barge Bill is a contract-driven financial auditing application that automates the validation of barge transportation invoices, identifies vendor overcharges, calculates client-recoverable costs, and reconciles accounting records against supporting documents.

The application converts unstructured invoice PDFs, including scanned documents, into traceable financial decisions using deterministic contract rules rather than relying on generative AI for financial calculations.

## 2. Key Findings

Analysis of the June–August 2026 baseline dataset produced the following results:

| Financial Metric | Amount |
|---|---:|
| Total billing exposure | $3,379,051.22 |
| PDF invoice total | $3,365,751.22 |
| Accounts payable total | $3,378,781.22 |
| Known contractual cost | $3,353,914.28 |
| Gross vendor overcharges | $12,436.94 |
| Credits already received | $600.00 |
| Outstanding vendor disputes | $11,836.94 |
| Unverified invoice exposure | $13,300.00 |
| Client-recoverable extras | $391,569.31 |
| Financial reconciliation difference | $0.00 |

### Processing Summary

- 36 invoice PDFs processed
- 202 charge lines validated
- 191 accepted charge lines
- 11 disputed charge lines
- 3 unverified AP invoices
- 41 audit findings
- Zero failed baseline documents
- 156 automated tests passed

### Client Billing Recommendations

| Client | June | July | August | Total |
|---|---:|---:|---:|---:|
| Sabine Pass | $130,219.29 | $119,215.24 | $130,055.09 | $379,489.62 |
| Ascension | $2,510.25 | $4,900.00 | $4,669.44 | $12,079.69 |
| Tensas | $0.00 | $0.00 | $0.00 | $0.00 |
| **Total** | **$132,729.54** | **$124,115.24** | **$134,724.53** | **$391,569.31** |

Client-recoverable extras represent calculated contractual billing recommendations, not confirmed collections or incremental profit.

## 3. Application Features

- Automatic baseline dataset loading
- Single and multiple PDF uploads
- Standalone invoice analysis
- Native PDF text extraction
- OCR processing for scanned invoices
- Contract-based Accept, Dispute, and Unknown decisions
- Vendor freight and fuel escalator validation
- Demurrage and storage calculations
- Duplicate invoice and duplicate service detection
- Credit memo reconciliation
- Automatic retrieval of additional monthly EIA diesel prices
- Client-specific billing calculations
- Written notice eligibility validation
- Cumulative tonnage cap tracking
- AP and PM tracker reconciliation
- Original PDF evidence highlighting
- Excel export using the supplied results template

## 4. System Architecture

The application follows a modular processing pipeline:

PDF Upload / Baseline Dataset  
↓  
Text Extraction and OCR  
↓  
Structured Invoice Parsing  
↓  
Contract Rule Validation  
↓  
Cross-Invoice Reconciliation  
↓  
Client Billing Calculations  
↓  
AP and PM Reconciliation  
↓  
Financial Summary and Audit Findings  
↓  
Interactive Dashboard and Excel Export

Each processing stage is separated into independently testable modules.

## 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.11 | Core application and financial logic |
| Streamlit | Interactive browser application |
| PyMuPDF | PDF extraction and evidence rendering |
| Tesseract OCR | Scanned document processing |
| Pandas | Data transformation and reconciliation |
| OpenPyXL | Excel template processing |
| Decimal | Financial calculation precision |
| Plotly | Interactive financial visualizations |
| Requests | External EIA data retrieval |
| Pytest | Automated regression testing |
| Git and GitHub | Version control |
| Streamlit Community Cloud | Application hosting |

## 6. Repository Structure

```text
barge-bill/
├── app.py
├── README.md
├── requirements.txt
├── requirements-lock.txt
├── packages.txt
├── .gitignore
├── .gitattributes
├── data/
│   ├── invoices/
│   ├── contract.json
│   ├── diesel_eia.csv
│   ├── ap_export.xlsx
│   ├── pm_tracker_sabine.xlsx
│   ├── notices_ascension.csv
│   └── results_template.xlsx
├── src/
│   ├── models.py
│   ├── config.py
│   ├── extractor.py
│   ├── parser.py
│   ├── diesel.py
│   ├── vendor.py
│   ├── reconciliation.py
│   ├── client.py
│   ├── accounting.py
│   ├── pipeline.py
│   └── export.py
├── tests/
└── audit_pipeline.py
```

## 7. Engineering Decisions

### Deterministic Financial Validation

Financial decisions are implemented through explicit contract rules and Decimal arithmetic. Each charge can be traced to its applicable clause, calculation, and source evidence.

### Unknown Is Not Zero

When supporting information is missing, the system identifies the amount as unverified rather than assuming that nothing is owed.

### Duplicate Protection

Document hashes prevent identical PDF uploads from increasing financial totals. Cross-invoice reconciliation separately identifies potentially duplicated transportation services.

### Credit Reconciliation

Credit memos are associated with their corresponding disputed charges to prevent double counting of financial recoveries.

### OCR Reliability

During testing, a scanned barge identifier was incorrectly extracted as PRT1519b6 instead of PRT1519b. Increasing the OCR resolution from 300 DPI to 450 DPI resolved the identified error without hardcoding an invoice-specific correction.

A regression test was added to verify all four barge identifiers and the corresponding $7,200 invoice total.

### External Fuel Data

Historical fuel prices are retained locally for reproducibility. Additional required months can be retrieved from the official EIA monthly Gulf Coast diesel dataset.

If an official price cannot be retrieved, the affected charge is flagged for review rather than calculated using an invented value.

## 8. Running Locally

Clone the repository:

```bash
git clone https://github.com/sudhakarreddy77/barge-bill.git
cd barge-bill
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate the environment on Windows:

```powershell
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Install Tesseract OCR separately and ensure its executable is available through the system PATH.

Launch the application:

```bash
python -m streamlit run app.py
```

Open http://localhost:8501 in a browser.

## 9. Testing and Reproducibility

Run the automated test suite:

```bash
python -m pytest -q
```

Latest local regression result:

```text
156 passed in 28.61s
```

Run the integrated financial audit:

```bash
python audit_pipeline.py
```

The verified baseline produces a financial reconciliation difference of $0.00.

## 10. Application Usage

1. Open the live application.
2. Select Baseline + uploads for the historical audit.
3. Alternatively, select Standalone uploads to analyze individual documents.
4. Upload one or more invoice PDFs.
5. Review financial metrics and disputed charges.
6. Inspect contract calculations and original PDF evidence.
7. Review client billing and accounting findings.
8. Download the completed Excel results workbook.

## 11. Known Limitations

- OCR accuracy depends on document quality and layout.
- Previously unseen invoice layouts may require additional parser support.
- Missing supporting records require manual verification.
- Standalone analysis may not include sufficient history for cumulative contractual limits or cross-invoice reconciliation.
- External fuel data retrieval depends on EIA availability.
- The application is a financial decision-support system and does not replace final accounting approval.

## 12. Use of AI

AI-assisted development was used to accelerate software architecture, implementation, debugging, test design, and documentation.

Financial rules were implemented explicitly and checked against source documents, contractual requirements, regression tests, and reconciliation totals.

## Author

**Sudhakar Reddy Gavini**
