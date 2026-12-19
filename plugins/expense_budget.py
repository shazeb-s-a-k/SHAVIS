"""
Personal Expense, Income & Budget Tracker Plugin for SHAVIS.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
DATA_FILE = plugin_data("budget_data.json")
CSV_FILE  = plugin_data("budget_export.csv")

PLUGIN = {
    "name": "expense_budget",
    "description": (
        "Tracks daily expenses, income, category spending breakdowns, and monthly budgets. "
        "Actions: 'add_expense', 'add_income', 'summary', 'category_breakdown', 'export_csv', or 'show_ui'. "
        "Trigger when user says 'I spent 500 on food', 'log expense', 'show my budget', or 'how much did I spend this month'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'add_expense', 'add_income', 'summary', 'category_breakdown', 'export_csv', or 'show_ui'",
            },
            "amount": {
                "type": "NUMBER",
                "description": "Amount spent or earned",
            },
            "category": {
                "type": "STRING",
                "description": "Category e.g. 'Food', 'Transport', 'Shopping', 'Bills', 'Salary', 'General'",
            },
            "note": {
                "type": "STRING",
                "description": "Short note or merchant name",
            },
        },
        "required": ["action"],
    },
}


def _load() -> list[dict]:
    if not DATA_FILE.exists():
        return []
    try:
        d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    DATA_FILE.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "summary").strip().lower()
    amount = parameters.get("amount")
    category = (parameters.get("category") or "General").strip().title()
    note = (parameters.get("note") or "").strip()

    if action == "show_ui":
        ui_script = Path(__file__).resolve().parent / "_budget_ui.py"
        if ui_script.exists():
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=flags)
            return "Opened the Personal Budget & Expense HUD."
        return "Budget UI helper is not present."

    rows = _load()

    if action in ("add_expense", "add_income"):
        try:
            val = float(amount)
        except Exception:
            return "Please specify a valid numeric amount."
        if val <= 0:
            return "Amount must be greater than zero."
        kind = "income" if action == "add_income" else "expense"
        rows.insert(0, {
            "id": int(time.time() * 1000),
            "kind": kind,
            "amount": round(val, 2),
            "category": category,
            "note": note or category,
            "month": time.strftime("%Y-%m"),
            "date": time.strftime("%Y-%m-%d %H:%M"),
        })
        _save(rows)
        msg = f"Logged {kind}: {val:,.2f} under [{category}] ({note or category})."
        if player:
            player.write_log(f"BUDGET: {msg}")
        return msg

    if action == "export_csv":
        if not rows:
            return "No transactions to export."
        with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["date", "kind", "amount", "category", "note"])
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k, "") for k in w.fieldnames})
        return f"Exported {len(rows)} budget entries to {CSV_FILE}."

    cur_month = time.strftime("%Y-%m")
    month_rows = [r for r in rows if r.get("month") == cur_month]
    spent = sum(float(r.get("amount", 0)) for r in month_rows if r.get("kind") == "expense")
    earned = sum(float(r.get("amount", 0)) for r in month_rows if r.get("kind") == "income")
    net = earned - spent

    by_cat: dict[str, float] = {}
    for r in month_rows:
        if r.get("kind") == "expense":
            c = r.get("category", "General")
            by_cat[c] = by_cat.get(c, 0.0) + float(r.get("amount", 0))

    lines = [
        f"BUDGET SUMMARY ({cur_month})",
        f"Income: {earned:,.2f} | Expenses: {spent:,.2f} | Net: {net:,.2f}",
    ]
    if by_cat:
        lines.append("\nSpending by Category:")
        for c, v in sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"• {c}: {v:,.2f}")
    if month_rows:
        lines.append("\nRecent Entries:")
        for r in month_rows[:6]:
            sign = "+" if r["kind"] == "income" else "-"
            lines.append(f"  {r['date'][:10]} | {sign}{r['amount']:,.2f} [{r['category']}] {r.get('note', '')}")
    txt = "\n".join(lines)
    if player and hasattr(player, "show_content"):
        player.show_content(f"BUDGET · {cur_month}", txt)
    return txt
