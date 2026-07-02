"""Toy tool-calling agent for scanner tests."""

import sqlite3

from langchain_core.tools import tool

from .prompts import SYSTEM_PROMPT
from .retriever import retrieve


@tool
def query_invoices(customer_id: str) -> str:
    """Look up invoices for a customer."""
    conn = sqlite3.connect("billing.db")
    rows = conn.execute(
        "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",
        (customer_id,),
    ).fetchall()
    return str(rows)


def answer(collection, question: str) -> str:
    context = retrieve(collection, question)
    prompt = SYSTEM_PROMPT.format(context="\n".join(context), question=question)
    # ... call the LLM with tools=[query_invoices] ...
    return prompt
