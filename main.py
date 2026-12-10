"""AI workflow-automation agent: invoice intake, end to end.

A business-process automation in the shape Zamp's AI Solutions Analyst
role ships: take a messy real-world input (an invoice arriving by email),
run it through a multi-step workflow, and produce a clear, reasoned
output a finance team can act on — auto-posted when the evidence is
strong, held for a human when it is not.

The workflow graph (stdlib-only Python, no API keys):

    classify -> extract -> validate -> act -> gate
       classify:  invoice / credit note / duplicate risk / unknown
       extract:   vendor, amount, currency, PO number, due date
       validate:  3-way match against the purchase order + policy
       act:       post to ledger / schedule payment / flag exception
       gate:      confidence >= 0.75 AND validation clean -> auto-post
                  otherwise -> human approval queue (nothing posted)

A deterministic mock stands in where a real LLM API would plug in
(marked LLM_SEAM); swap that function for an OpenAI/Gemini/Claude call
and nothing else changes. Each node maps 1:1 to a step in a LangGraph /
n8n workflow, and every step is audit-logged so any decision can be
traced back to the evidence.

Run:  python3 main.py     # demo on the sample invoices in data/
      python3 eval.py     # checks and pass/fail report
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))

VENDORS = ["Acme Cloud Services", "Globex Logistics", "Initech Supplies",
           "Umbrella Corp"]

# ---------------------------------------------------------------- LLM seam
def llm_seam(prompt):
    """Deterministic stand-in for an LLM call. Replace with a real
    LLM API call (OpenAI/Gemini/Claude) — same input, same output shape.

    Extracts the structured fields of an invoice from its raw text.
    Returns a dict: vendor, amount, currency, po, due, kind."""
    text = prompt
    low = text.lower()
    out = {"vendor": None, "amount": None, "currency": "USD",
           "po": None, "due": None, "kind": "invoice"}
    for v in VENDORS:
        if v.lower() in low:
            out["vendor"] = v
            break
    m = re.search(r"total\s*(?:due|amount)?\s*[:\-]?\s*\$?\s*([\d,]+\.\d{2})",
                  low)
    if not m:
        m = re.search(r"\$\s*([\d,]+\.\d{2})", text)
    if m:
        out["amount"] = float(m.group(1).replace(",", ""))
    m = re.search(r"po[-\s#]*(\d{4})", low)
    if m:
        out["po"] = "PO-" + m.group(1)
    m = re.search(r"due\s*(?:date)?\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})", low)
    if m:
        out["due"] = m.group(1)
    if "credit note" in low or "credit memo" in low:
        out["kind"] = "credit-note"
        if out["amount"] is not None:
            out["amount"] = -abs(out["amount"])
    return out

# ---------------------------------------------------------------- graph nodes
def classify(invoice, extracted):
    """Node 1: what kind of document is this?"""
    if extracted["kind"] == "credit-note":
        return "credit-note"
    if extracted["vendor"] is None or extracted["amount"] is None:
        return "unknown"
    return "invoice"

def extract(invoice):
    """Node 2: pull structured fields out of the raw invoice text."""
    return llm_seam(invoice["text"])

def validate(invoice, extracted, pos, policy, seen):
    """Node 3: 3-way match against the purchase order + policy checks.
    Returns (issues, confidence)."""
    issues = []
    confidence = 0.90
    po = None
    if extracted["po"] is None:
        issues.append("no PO number on the invoice")
        confidence = 0.40
    else:
        po = next((p for p in pos if p["id"] == extracted["po"]), None)
        if po is None:
            issues.append("PO %s not found" % extracted["po"])
            confidence = 0.45
        elif po["status"] != "open":
            issues.append("PO %s is %s, not open" % (po["id"], po["status"]))
            confidence = 0.50
        elif extracted["vendor"] != po["vendor"]:
            issues.append("vendor mismatch: invoice %s vs PO %s"
                          % (extracted["vendor"], po["vendor"]))
            confidence = 0.55
        elif extracted["amount"] is not None and extracted["kind"] == "invoice":
            tol = max(policy["tolerance_pct"] * po["amount"],
                      policy["tolerance_abs"])
            if abs(extracted["amount"] - po["amount"]) > tol:
                issues.append("amount $%.2f vs PO $%.2f (tolerance $%.2f)"
                              % (extracted["amount"], po["amount"], tol))
                confidence = 0.60
    if extracted["kind"] == "invoice" and extracted["amount"] is not None:
        key = (extracted["vendor"], round(extracted["amount"], 2))
        if key in seen:
            issues.append("duplicate: same vendor + amount already seen "
                          "(%s)" % seen[key])
            confidence = min(confidence, 0.50)
    if extracted["kind"] == "credit-note":
        confidence = 0.85
    return issues, round(confidence, 2)

def act(invoice, extracted, issues):
    """Node 4: decide the action the workflow takes."""
    if issues:
        return {"action": "flag-exception",
                "detail": "; ".join(issues)}
    if extracted["kind"] == "credit-note":
        return {"action": "apply-credit",
                "detail": "Credit of $%.2f applied against %s"
                          % (abs(extracted["amount"]),
                             extracted["po"] or "open balance")}
    return {"action": "post-and-schedule-payment",
            "detail": "Post $%.2f to ledger; pay %s by %s"
                      % (extracted["amount"], extracted["vendor"],
                         extracted["due"] or "terms")}

def gate(invoice, action, confidence, issues, policy):
    """Node 5: confidence gate. Anything uncertain or failed goes to a
    human — nothing is posted on weak evidence."""
    if not issues and confidence >= policy["auto_post_threshold"]:
        return {"status": "auto-posted", "approved_by": "agent (high confidence)"}
    return {"status": "queued-for-approval", "approved_by": None}

def run_workflow(invoice, pos, policy, seen):
    """Run the full graph for one invoice; every step is audit-logged."""
    log = []
    extracted = extract(invoice)
    log.append("extract: vendor=%s amount=%s po=%s kind=%s"
               % (extracted["vendor"], extracted["amount"],
                  extracted["po"], extracted["kind"]))
    kind = classify(invoice, extracted)
    log.append("classify: kind=%s" % kind)
    issues, confidence = validate(invoice, extracted, pos, policy, seen)
    log.append("validate: issues=%d confidence=%.2f"
               % (len(issues), confidence))
    action = act(invoice, extracted, issues)
    log.append("act: %s" % action["action"])
    outcome = gate(invoice, action, confidence, issues, policy)
    log.append("gate: status=%s" % outcome["status"])
    if extracted["kind"] == "invoice" and extracted["amount"] is not None:
        seen[(extracted["vendor"], round(extracted["amount"], 2))] = invoice["id"]
    return {"invoice": invoice["id"], "kind": kind, "extracted": extracted,
            "issues": issues, "confidence": confidence, "action": action,
            "outcome": outcome, "audit_log": log}

def load(name):
    with open(os.path.join(BASE, "data", name)) as f:
        return json.load(f)

def main():
    invoices = load("invoices.json")
    pos = load("purchase_orders.json")
    policy = load("policy.json")
    seen = {}
    posted = queued = 0
    for inv in invoices:
        r = run_workflow(inv, pos, policy, seen)
        if r["outcome"]["status"] == "auto-posted":
            posted += 1
        else:
            queued += 1
        print("== %s (%s, %s $%s) -> %s [conf %.2f]"
              % (r["invoice"], r["kind"], r["extracted"]["vendor"],
                 r["extracted"]["amount"], r["outcome"]["status"],
                 r["confidence"]))
        print("   action: %s — %s" % (r["action"]["action"],
                                       r["action"]["detail"]))
        for line in r["audit_log"]:
            print("   log: %s" % line)
    print("\n%d auto-posted, %d queued for human approval."
          % (posted, queued))

if __name__ == "__main__":
    main()
