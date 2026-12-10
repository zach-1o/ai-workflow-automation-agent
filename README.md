# AI Workflow-Automation Agent

Built by Amit Sahu (Bengaluru, India — available full-time now, on-site in India) as a working example of the kind of AI workflow an AI Solutions Analyst ships for enterprise customers: a messy business process, turned into an automation that actually runs end to end.

## The problem
A finance team receives invoices by email — same vendors, different formats, and the exceptions are where the money leaks: an amount that doesn't match the purchase order, a duplicate resend, an invoice with no PO at all, a credit note mixed in with the invoices. A demo that auto-posts everything is not the job; a workflow that knows when to hold for a human is.

## What this does
A multi-step workflow graph, implemented in stdlib-only Python (no API keys needed). The graph is:

```
classify → extract → validate → act → gate
   classify: invoice / credit note / unknown
   extract:  vendor, amount, currency, PO number, due date from raw text
   validate: 3-way match against the purchase order + policy checks
   act:      post to ledger / apply credit / flag the exception
   gate:     clean + confidence ≥ 0.75 → auto-post
             anything else → human approval queue (nothing posted)
```

- **Classify:** invoice vs credit note vs unknown document.
- **Extract:** structured fields pulled from the raw email text.
- **Validate:** vendor matches the PO, amount within the greater of 2% or $100, PO open, no duplicate (same vendor + amount already seen), PO present at all.
- **Act:** posts clean invoices and schedules payment, applies credit notes, flags exceptions with the reason attached.
- **Gate:** below 0.75 confidence, or any validation issue, the invoice goes to a human approval queue instead of being posted.
- **Audit log:** every graph node logs its decision, so any posting can be traced back to the evidence.

A deterministic mock stands in where a real LLM API would plug in (marked `LLM_SEAM` in the code); swap that function for an OpenAI/Gemini/Claude call and nothing else changes. To run it against LangGraph/LangChain or n8n for real, each node maps 1:1 to a workflow step.

On the 6 sample invoices in `data/`: 3 auto-posted (two clean invoices, one credit note), 3 queued for a human — an amount mismatch, a duplicate resend, and an invoice with no PO.

## Run it
```bash
python3 main.py        # demo on the sample invoices in data/
python3 eval.py        # runs the checks and prints a pass/fail report
```

Eval checks (27): classification on the 6-invoice gold set, extraction of vendor/amount/PO from raw text, the three exception paths (amount mismatch, duplicate, missing PO), the credit-note path, the confidence gate never auto-approving a failed validation, a complete 5-node audit log, and the end-to-end batch split (3 posted / 3 queued).

## How it maps to the Zamp AI Solutions Analyst role
| Posting requirement | Where it is shown here |
|---|---|
| Turn a real business process into an AI workflow | Invoice intake: email → structured fields → validated action |
| Build on a code-generation platform, own it end-to-end | Spec → build → test → monitor, with evals as the test suite |
| Handle the messy, exception-riddled way work actually happens | Duplicate, mismatch, missing-PO and credit-note cases by design |
| Prove the impact in plain language | Every run prints the decision, the reason, and the audit trail |

## Push it to GitHub
```bash
cd ai-workflow-automation-agent
git init
git add .
git commit -m "Initial commit: AI Workflow-Automation Agent"
git branch -M main
git remote add origin https://github.com/zach-1o/ai-workflow-automation-agent.git
git push -u origin main
```
Repo name: `ai-workflow-automation-agent` — create it on github.com/zach-1o first (empty repo, no README).
