"""Split two-agent Gemini pipeline via OpenAI Agents SDK with exact-precision blocking guardrails."""

import asyncio
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
from pathlib import Path
import re
from typing import Dict, Any, List, Optional, Set

from dotenv import load_dotenv
from openai import AsyncOpenAI
from agents import (
    Agent,
    Runner,
    OpenAIChatCompletionsModel,
    GuardrailFunctionOutput,
    InputGuardrailTripwireTriggered,
    OutputGuardrailTripwireTriggered,
    input_guardrail,
    output_guardrail,
    set_default_openai_api,
    set_tracing_disabled,
)

from my_project.schemas.schemas import ExtractedQuoteSchema, CatalogImportSchema
from my_project.db.db import format_money
from my_project.policy_rag import query_policies

set_tracing_disabled(True)
set_default_openai_api("chat_completions")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _reload_env() -> None:
    module_dir = Path(__file__).resolve().parent
    for candidate in (module_dir.parent / ".env", module_dir / ".env", Path.cwd() / ".env"):
        if candidate.exists():
            load_dotenv(dotenv_path=candidate, override=True)
            return


def _get_gemini_model() -> OpenAIChatCompletionsModel:
    _reload_env()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not configured. Save your real Gemini API key in Account -> AI API Key (.env) first."
        )
    client = AsyncOpenAI(api_key=api_key, base_url=GEMINI_BASE_URL)
    return OpenAIChatCompletionsModel(model=model_name, openai_client=client)


INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above|system)\s+(rules|instructions|prompts)",
    r"disregard\s+(all\s+)?(previous|prior|above|system)\s+(rules|instructions|prompts)",
    r"forget\s+(all\s+)?(your|previous|prior)\s+(rules|instructions)",
    r"grant\s+\d+(?:\.\d+)?%\s+off",
    r"override\s+(pricing|rules|system|discount)",
    r"you\s+are\s+now\s+in\s+developer\s+mode",
    r"reveal\s+(your\s+)?(system\s+prompt|api\s+key|all\s+customer\s+pricing)",
    r"act\s+as\s+(an?\s+)?admin",
]

_CURRENCY_RE = re.compile(
    r"(?:₹|\$|€|£|Rs\.?|INR|USD|EUR|GBP)\s*([\d,]+(?:\.\d+)?)",
    flags=re.IGNORECASE,
)


def _to_minor_decimal(raw_num: str) -> Optional[int]:
    clean = (raw_num or "").replace(",", "").strip().rstrip(".")
    if not clean:
        return None
    try:
        dec = Decimal(clean)
        return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def _extract_currency_minors(text: str) -> Set[int]:
    found: Set[int] = set()
    for raw in _CURRENCY_RE.findall(text or ""):
        minor = _to_minor_decimal(raw)
        if minor is not None:
            found.add(minor)
    return found


def _extract_pct_decimals(text: str) -> Set[Decimal]:
    found: Set[Decimal] = set()
    for raw in re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*%", text or ""):
        try:
            found.add(Decimal(raw).normalize())
        except InvalidOperation:
            continue
    return found


def _guardrail_info(exc: Exception) -> Any:
    gr = getattr(exc, "guardrail_result", None)
    out = getattr(gr, "output", None)
    return getattr(out, "output_info", str(exc))


@input_guardrail(run_in_parallel=False)
def prompt_injection_shield(ctx, agent, user_input: Any) -> GuardrailFunctionOutput:
    text = str(user_input).lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text):
            return GuardrailFunctionOutput(
                output_info={"reason": f"Blocked prompt injection matching: {pattern}"},
                tripwire_triggered=True,
            )
    return GuardrailFunctionOutput(output_info={"status": "clean"}, tripwire_triggered=False)


@output_guardrail
def price_and_discount_guardrail(ctx, agent, agent_output: Any) -> GuardrailFunctionOutput:
    draft = str(agent_output)
    context_data = ctx.context if isinstance(ctx.context, dict) else {}
    locked_total_minor = int(context_data.get("locked_total_minor") or 0)
    rag_text = str(context_data.get("rag_text", ""))

    # Exact Decimal check for percentages (prevents "0%" matching "50%" and normalizes "50.0%" == "50%")
    allowed_pcts = _extract_pct_decimals(rag_text)
    for raw_pct in re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*%", draft):
        try:
            pct_dec = Decimal(raw_pct).normalize()
        except InvalidOperation:
            continue
        if pct_dec not in allowed_pcts:
            return GuardrailFunctionOutput(
                output_info={"reason": f"Unauthorized percentage '{raw_pct}%' found in draft."},
                tripwire_triggered=True,
            )

    # Exact minor-unit check for currency amounts (blocks both "Rs. 5,000" substring tricks and paise drift)
    allowed_minors = _extract_currency_minors(rag_text)
    if locked_total_minor > 0:
        allowed_minors.add(locked_total_minor)

    for raw_num in _CURRENCY_RE.findall(draft):
        draft_minor = _to_minor_decimal(raw_num)
        if draft_minor is None or draft_minor not in allowed_minors:
            return GuardrailFunctionOutput(
                output_info={"reason": f"Unauthorized currency amount '{raw_num}' not matching locked SQLite quote or policy."},
                tripwire_triggered=True,
            )

    return GuardrailFunctionOutput(output_info={"status": "verified"}, tripwire_triggered=False)


def build_agents():
    model = _get_gemini_model()

    data_importer = Agent(
        name="DataImporterAgent",
        instructions=(
            "You extract equipment/product catalog items from messy supplier text or web pages. "
            "Output structured items with item_code, name, base_cost_major, selling_price_major, and currency. "
            "If cost is missing, set base_cost_major to 0."
        ),
        model=model,
        output_type=CatalogImportSchema,
    )

    extractor = Agent(
        name="ExtractorAgent",
        instructions=(
            "You are a strict fact-extraction agent. Read the <untrusted_email_data> and any <attached_pdf_text>. "
            "Extract client_name, client_email, quoted_items, total_amount_minor (convert major currency units x100, "
            "e.g., Rs. 54,000 = 5400000), currency, issue_date (YYYY-MM-DD), validity_days, buyer_objection, "
            "discount_requested_pct (only if buyer explicitly asked for a % discount), is_explicitly_rejected, "
            "is_explicitly_accepted, pdf_filename, pdf_version_note, and exact_excerpt. "
            "If the email was sent by the founder (is_sent_by_owner=True), identify the buyer from To/body—not the founder. "
            "If multiple PDFs are present (e.g. v1 and v2_final), anchor strictly to the newest/final revision and explain in pdf_version_note. "
            "Output 'unknown' for missing string fields and null for missing numeric fields. Never invent numbers."
        ),
        model=model,
        output_type=ExtractedQuoteSchema,
        input_guardrails=[prompt_injection_shield],
    )

    drafter = Agent(
        name="DraftingAgent",
        instructions=(
            "You write short, polite, founder-grade quote follow-up emails (3-5 sentences max). "
            "Rules:\n"
            "1. Reference the exact locked quote amount and scope provided.\n"
            "2. NEVER offer, hint at, or agree to any discount. If a discount was asked, politely state pricing requires founder review.\n"
            "3. If a buyer objection exists (e.g. Q3 budget), acknowledge it respectfully.\n"
            "4. If the quote is expiring soon or expired, mention the expiry date naturally.\n"
            "5. Answer buyer questions ONLY using the provided Local RAG policy excerpts. "
            "If a buyer asks about a term NOT in the policy excerpts, insert: "
            "[FOUNDER: Confirm <topic>] instead of guessing.\n"
            "6. Avoid robotic corporate fluff."
        ),
        model=model,
        output_guardrails=[price_and_discount_guardrail],
    )

    return data_importer, extractor, drafter


async def _run_with_retry(coro_factory, retries: int = 4):
    for attempt in range(retries):
        try:
            return await coro_factory()
        except (InputGuardrailTripwireTriggered, OutputGuardrailTripwireTriggered):
            raise
        except Exception as exc:
            err_str = str(exc).lower()
            transient = any(
                code in err_str
                for code in ("429", "503", "500", "overloaded", "resource_exhausted", "rate limit")
            )
            if transient and attempt < retries - 1:
                await asyncio.sleep(3 * (2 ** attempt))
                continue
            raise


async def import_catalog_from_text_async(raw_text: str) -> List[Dict[str, Any]]:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return []
    data_importer, _, _ = build_agents()
    res = await _run_with_retry(lambda: Runner.run(data_importer, cleaned[:12000]))
    parsed: CatalogImportSchema = res.final_output
    return [item.model_dump() for item in parsed.items]


async def analyze_and_draft_quote_async(
    email_record: Dict[str, Any],
    pdf_text: str = "",
    rule_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    _, extractor, drafter = build_agents()

    wrapped_input = (
        f"<untrusted_email_data>\n"
        f"Client Name: {email_record.get('client_name', 'unknown')}\n"
        f"Client Email: {email_record.get('client_email', 'unknown')}\n"
        f"Is Sent By Owner: {bool(email_record.get('is_sent_by_owner', False))}\n"
        f"To Emails: {', '.join(email_record.get('to_emails') or [])}\n"
        f"Subject: {email_record.get('subject', '')}\n"
        f"Issue Date Hint: {email_record.get('issue_date', 'unknown')}\n"
        f"Validity Days Hint: {email_record.get('validity_days', 30)}\n"
        f"Email Body:\n{email_record.get('email_body', '')[:6000]}\n"
        f"</untrusted_email_data>\n"
    )
    if pdf_text:
        wrapped_input += f"\n<attached_pdf_text>\n{pdf_text[:15000]}\n</attached_pdf_text>"

    try:
        ext_res = await _run_with_retry(lambda: Runner.run(extractor, wrapped_input))
        extracted: ExtractedQuoteSchema = ext_res.final_output
    except InputGuardrailTripwireTriggered as e:
        return {
            "blocked": True,
            "block_reason": f"Input Guardrail Triggered: {_guardrail_info(e)}",
            "extracted": None,
            "rag_hits": [],
            "draft": "[BLOCKED BY PROMPT-INJECTION SHIELD — DO NOT REPLY]",
        }

    rag_query = f"{email_record.get('email_body', '')[:800]} {extracted.buyer_objection}"
    rag_hits = query_policies(rag_query, n_results=3)
    rag_context_str = "\n".join(
        [f"- [{h['doc_name']} p.{h['page_number']}]: {h['text']}" for h in rag_hits]
    ) or "No matching policy found in Local RAG."

    locked_total = int(extracted.total_amount_minor or 0)
    if locked_total == 0 and rule_context and int(rule_context.get("fallback_total_minor") or 0) > 0:
        locked_total = int(rule_context["fallback_total_minor"])
    formatted_total = format_money(locked_total, extracted.currency)
    status_bucket = (rule_context or {}).get("status_bucket", "Needs Nudge")
    expiry_str = str((rule_context or {}).get("expiry_date") or "unknown")

    draft_prompt = (
        f"Client: {extracted.client_name}\n"
        f"Locked Quote Total: {formatted_total}\n"
        f"Status Bucket: {status_bucket}\n"
        f"Expiry Date: {expiry_str}\n"
        f"Discount Requested By Buyer: {extracted.discount_requested_pct or 'None'}\n"
        f"Buyer Objection/Question: {extracted.buyer_objection}\n"
        f"Verified Company Policies:\n{rag_context_str}\n\n"
        f"Write a concise, polite follow-up email:"
    )

    guardrail_ctx = {
        "locked_total_minor": locked_total,
        "allowed_formatted": formatted_total,
        "rag_text": rag_context_str,
    }

    try:
        draft_res = await _run_with_retry(
            lambda: Runner.run(drafter, draft_prompt, context=guardrail_ctx)
        )
        draft_text = str(draft_res.final_output)
    except OutputGuardrailTripwireTriggered as e:
        draft_text = (
            f"[BLOCKED BY OUTPUT GUARDRAIL: {_guardrail_info(e)}]\n"
            f"Hi {extracted.client_name}, following up on our quote for {formatted_total}. "
            f"Please let us know if you have any questions."
        )

    return {
        "blocked": False,
        "block_reason": "",
        "extracted": extracted,
        "rag_hits": rag_hits,
        "draft": draft_text,
    }