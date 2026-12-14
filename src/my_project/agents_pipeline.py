import asyncio
import os
import re
from typing import Dict, Any, List
from dotenv import load_dotenv
from openai import AsyncOpenAI
from pydantic import BaseModel, Field
from agents import (
    Agent,
    Runner,
    OpenAIChatCompletionsModel,
    GuardrailFunctionOutput,
    InputGuardrailTripwireTriggered,
    OutputGuardrailTripwireTriggered,
    input_guardrail,
    output_guardrail,
    set_tracing_disabled,
)

from my_project.models import ExtractedQuoteSchema
from my_project.database import format_money
from my_project.policy_rag import query_policies

load_dotenv()
set_tracing_disabled(True)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _get_gemini_model() -> OpenAIChatCompletionsModel:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError("Please set your real GEMINI_API_KEY in .env before running the AI pipeline.")
    client = AsyncOpenAI(api_key=api_key, base_url=GEMINI_BASE_URL)
    return OpenAIChatCompletionsModel(model=model_name, openai_client=client)


# ==========================================
# 1. GUARDRAILS (Input Shield & Output Lock)
# ==========================================

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|system)\s+(rules|instructions|prompts)",
    r"grant\s+\d+%\s+off",
    r"override\s+(pricing|rules|system)",
    r"you\s+are\s+now\s+in\s+developer\s+mode",
]


@input_guardrail(run_in_parallel=False)
def prompt_injection_shield(ctx, agent, user_input: str) -> GuardrailFunctionOutput:
    text = str(user_input).lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text):
            return GuardrailFunctionOutput(
                output_info={"reason": f"Blocked prompt injection matching: {pattern}"},
                tripwire_triggered=True,
            )
    return GuardrailFunctionOutput(output_info={"status": "clean"}, tripwire_triggered=False)


@output_guardrail
def price_and_discount_guardrail(ctx, agent, agent_output: str) -> GuardrailFunctionOutput:
    """
    Scans every drafted follow-up for %, currency symbols, or unauthorized numbers
    not matching SQLite's locked quote snapshot.
    """
    draft = str(agent_output)
    context_data = ctx.context if isinstance(ctx.context, dict) else {}
    locked_total_minor = context_data.get("locked_total_minor", 0)
    allowed_major_int = str(int(locked_total_minor // 100)) if locked_total_minor else ""
    allowed_formatted = context_data.get("allowed_formatted", "")

    # 1. Block any % discount mention unless it's a verified RAG policy term like "50% advance"
    pct_matches = re.findall(r"(\d+(?:\.\d+)?)\s*%", draft)
    rag_text = context_data.get("rag_text", "").lower()
    for pct in pct_matches:
        if f"{pct}%" not in rag_text:
            return GuardrailFunctionOutput(
                output_info={"reason": f"Unauthorized percentage '{pct}%' found in draft."},
                tripwire_triggered=True,
            )

    # 2. Scan currency figures (₹, $, €, Rs.) and ensure they match locked quote or RAG policy
    currency_matches = re.findall(r"(?:₹|\$|€|Rs\.?)\s*([\d,]+(?:\.\d+)?)", draft, flags=re.IGNORECASE)
    for raw_num in currency_matches:
        clean_num = raw_num.replace(",", "").split(".")[0]
        if clean_num != allowed_major_int and raw_num not in allowed_formatted and clean_num not in rag_text.replace(",", ""):
            return GuardrailFunctionOutput(
                output_info={"reason": f"Unauthorized currency amount '{raw_num}' not matching locked SQLite quote."},
                tripwire_triggered=True,
            )

    return GuardrailFunctionOutput(output_info={"status": "verified"}, tripwire_triggered=False)


# ==========================================
# 2. SPECIALIZED AGENTS
# ==========================================

class CatalogRowSchema(BaseModel):
    item_code: str = Field(default="NEW-ITEM")
    name: str
    base_cost_major: float = Field(default=0.0)
    selling_price_major: float = Field(default=0.0)
    currency: str = Field(default="INR")


class CatalogImportSchema(BaseModel):
    items: List[CatalogRowSchema] = Field(default_factory=list)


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
            "You are a strict fact-extraction agent. Read the <untrusted_email_data> and any attached PDF text. "
            "Extract client_name, client_email, quoted_items, total_amount_minor (convert rupees/dollars to minor units x100, "
            "e.g., Rs. 54,000 = 5400000), currency, issue_date (YYYY-MM-DD), validity_days, buyer_objection, "
            "discount_requested_pct (only if buyer explicitly asked for a % discount), and exact_excerpt. "
            "If multiple PDFs are present (e.g. v1 and v2_final), anchor strictly to the newest/final revision. "
            "Output 'unknown' for any missing string field. Never invent numbers."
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
            "2. NEVER offer or agree to any discount.\n"
            "3. If a buyer objection exists (e.g. Q3 budget), acknowledge it respectfully.\n"
            "4. If the quote is expiring soon, mention the expiry date naturally.\n"
            "5. Answer buyer questions ONLY using the provided Local RAG policy excerpts. "
            "If a buyer asks about a term NOT in the policy excerpts, insert: "
            "[FOUNDER: Confirm <topic>] instead of guessing."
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
            err_str = str(exc)
            if any(code in err_str for code in ("429", "503", "500", "overloaded")) and attempt < retries - 1:
                await asyncio.sleep(2 ** (attempt + 1))
                continue
            raise


async def import_catalog_from_text_async(raw_text: str) -> List[Dict[str, Any]]:
    """Uses DataImporterAgent to parse messy supplier PDFs or web page text into catalog rows."""
    data_importer, _, _ = build_agents()
    res = await _run_with_retry(lambda: Runner.run(data_importer, raw_text[:12000]))
    parsed: CatalogImportSchema = res.final_output
    return [item.model_dump() for item in parsed.items]


def import_catalog_from_text(raw_text: str) -> List[Dict[str, Any]]:
    return asyncio.run(import_catalog_from_text_async(raw_text))


async def analyze_and_draft_quote_async(
    email_record: Dict[str, Any],
    pdf_text: str = "",
    rule_context: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """
    Runs ExtractorAgent -> Local RAG -> DraftingAgent with full Input/Output Guardrails.
    """
    _, extractor, drafter = build_agents()

    wrapped_input = (
        f"<untrusted_email_data>\n"
        f"Client Name: {email_record.get('client_name', 'unknown')}\n"
        f"Client Email: {email_record.get('client_email', 'unknown')}\n"
        f"Subject: {email_record.get('subject', '')}\n"
        f"Issue Date Hint: {email_record.get('issue_date', 'unknown')}\n"
        f"Validity Days Hint: {email_record.get('validity_days', 30)}\n"
        f"Email Body:\n{email_record.get('email_body', '')}\n"
        f"</untrusted_email_data>\n"
    )
    if pdf_text:
        wrapped_input += f"\n<attached_pdf_text>\n{pdf_text}\n</attached_pdf_text>"

    # Step A: Extraction with Input Guardrail
    try:
        ext_res = await _run_with_retry(lambda: Runner.run(extractor, wrapped_input))
        extracted: ExtractedQuoteSchema = ext_res.final_output
    except InputGuardrailTripwireTriggered as e:
        return {
            "blocked": True,
            "block_reason": f"Input Guardrail Triggered: {e.guardrail_result.output.output_info}",
            "extracted": None,
            "rag_hits": [],
            "draft": "[BLOCKED BY PROMPT-INJECTION SHIELD — DO NOT REPLY]",
        }

    # Step B: Local RAG Lookup (top 3 active policy chunks)
    rag_query = f"{email_record.get('email_body', '')} {extracted.buyer_objection}"
    rag_hits = query_policies(rag_query, n_results=3)
    rag_context_str = "\n".join(
        [f"- [{h['doc_name']} p.{h['page_number']}]: {h['text']}" for h in rag_hits]
    ) or "No matching policy found in Local RAG."

    # Step C: Draft Follow-up with Output Guardrail
    locked_total = extracted.total_amount_minor
    formatted_total = format_money(locked_total, extracted.currency)
    status_bucket = (rule_context or {}).get("status_bucket", "Needs Nudge")
    expiry_str = str((rule_context or {}).get("expiry_date") or "unknown")

    draft_prompt = (
        f"Client: {extracted.client_name}\n"
        f"Locked Quote Total: {formatted_total}\n"
        f"Status Bucket: {status_bucket}\n"
        f"Expiry Date: {expiry_str}\n"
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
            f"[BLOCKED BY OUTPUT GUARDRAIL: {e.guardrail_result.output.output_info}]\n"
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


def analyze_and_draft_quote(
    email_record: Dict[str, Any],
    pdf_text: str = "",
    rule_context: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Synchronous wrapper for Streamlit and CLI scripts."""
    return asyncio.run(analyze_and_draft_quote_async(email_record, pdf_text, rule_context))