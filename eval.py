"""Eval harness for the invoice-intake workflow agent.

Checks the graph end to end on gold cases: classification, extraction,
3-way PO validation, the duplicate / missing-PO / amount-mismatch
exceptions, the confidence gate, and the audit trail. Prints PASS/FAIL
per check and exits non-zero if anything fails.
"""
import sys

from main import act, classify, extract, gate, load, run_workflow, validate

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, ok, detail))
    print("%s %s %s" % ("PASS" if ok else "FAIL", name,
                        ("— " + detail) if detail else ""))


def main():
    invoices = {i["id"]: i for i in load("invoices.json")}
    pos = load("purchase_orders.json")
    policy = load("policy.json")

    # 1. Classification on the gold set.
    gold_kind = {"INV-201": "invoice", "INV-202": "invoice",
                 "INV-203": "invoice", "INV-204": "invoice",
                 "INV-205": "invoice", "INV-206": "credit-note"}
    for iid, want in gold_kind.items():
        got = classify(invoices[iid], extract(invoices[iid]))
        check("classify %s == %s" % (iid, want), got == want, "got %s" % got)

    # 2. Extraction pulls the right structured fields from raw text.
    ex = extract(invoices["INV-201"])
    check("extract INV-201 vendor", ex["vendor"] == "Acme Cloud Services",
          "got %s" % ex["vendor"])
    check("extract INV-201 amount", ex["amount"] == 4800.00,
          "got %s" % ex["amount"])
    check("extract INV-201 PO", ex["po"] == "PO-1001", "got %s" % ex["po"])
    ex = extract(invoices["INV-202"])
    check("extract INV-202 vendor", ex["vendor"] == "Globex Logistics")
    check("extract INV-202 amount", ex["amount"] == 12300.00,
          "got %s" % ex["amount"])
    ex = extract(invoices["INV-206"])
    check("extract INV-206 credit note is negative",
          ex["kind"] == "credit-note" and ex["amount"] == -1200.00,
          "got %s %s" % (ex["kind"], ex["amount"]))

    # 3. Validation: clean invoices pass, exceptions are caught.
    seen = {}
    r = run_workflow(invoices["INV-201"], pos, policy, seen)
    check("INV-201 auto-posted", r["outcome"]["status"] == "auto-posted",
          "got %s" % r["outcome"]["status"])
    check("INV-201 action posts and schedules payment",
          r["action"]["action"] == "post-and-schedule-payment")
    r = run_workflow(invoices["INV-202"], pos, policy, seen)
    check("INV-202 auto-posted", r["outcome"]["status"] == "auto-posted")
    r = run_workflow(invoices["INV-203"], pos, policy, seen)
    check("INV-203 amount mismatch queued",
          r["outcome"]["status"] == "queued-for-approval",
          "got %s" % r["outcome"]["status"])
    check("INV-203 names the mismatch",
          any("amount" in i for i in r["issues"]), "; ".join(r["issues"]))
    r = run_workflow(invoices["INV-204"], pos, policy, seen)
    check("INV-204 duplicate queued",
          r["outcome"]["status"] == "queued-for-approval",
          "got %s" % r["outcome"]["status"])
    check("INV-204 names the duplicate",
          any("duplicate" in i for i in r["issues"]), "; ".join(r["issues"]))
    r = run_workflow(invoices["INV-205"], pos, policy, seen)
    check("INV-205 missing PO queued",
          r["outcome"]["status"] == "queued-for-approval",
          "got %s" % r["outcome"]["status"])
    check("INV-205 names the missing PO",
          any("no PO" in i for i in r["issues"]), "; ".join(r["issues"]))
    r = run_workflow(invoices["INV-206"], pos, policy, seen)
    check("INV-206 credit note auto-posted",
          r["outcome"]["status"] == "auto-posted",
          "got %s" % r["outcome"]["status"])
    check("INV-206 action applies the credit",
          r["action"]["action"] == "apply-credit")

    # 4. The gate never auto-approves a queued item.
    issues, conf = validate(invoices["INV-203"], extract(invoices["INV-203"]),
                            pos, policy, {})
    out = gate(invoices["INV-203"], act(invoices["INV-203"],
               extract(invoices["INV-203"]), issues), conf, issues, policy)
    check("gate never auto-approves a failed validation",
          out["status"] == "queued-for-approval" and out["approved_by"] is None)

    # 5. Every run produces a full audit log (one entry per graph node).
    seen = {}
    r = run_workflow(invoices["INV-201"], pos, policy, seen)
    check("audit log covers all 5 nodes", len(r["audit_log"]) == 5,
          "%d entries" % len(r["audit_log"]))
    check("audit log records the gate decision",
          any(l.startswith("gate:") for l in r["audit_log"]))

    # 6. End-to-end batch: 3 auto-posted, 3 queued for a human.
    seen = {}
    results = [run_workflow(i, pos, policy, seen) for i in load("invoices.json")]
    posted = sum(1 for x in results if x["outcome"]["status"] == "auto-posted")
    queued = sum(1 for x in results
                 if x["outcome"]["status"] == "queued-for-approval")
    check("batch: 3 auto-posted, 3 queued", posted == 3 and queued == 3,
          "%d posted, %d queued" % (posted, queued))

    failed = [c for c in CHECKS if not c[1]]
    print("\n%d/%d checks passed." % (len(CHECKS) - len(failed), len(CHECKS)))
    if failed:
        print("FAILED: %s" % ", ".join(c[0] for c in failed))
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
