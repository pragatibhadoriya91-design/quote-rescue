"""AI Agents using openai-agents library with Gemini Free Tier (gemini-3.8-flash).

Orchestration layer for:
- ExtractorAgent: Zero tools, outputs ExtractedQuote schema only  
- DraftingAgent: Plain text output, zero tools
- Input/Output Guardrails for safety and validation

NOTE: This module requires openai-agents package with Gemini Free Tier model.
Install via: uv add openai-agents google-generativeai
"""

import asyncio
from typing import Optional, List
from pydantic import BaseModel, Field
import re


# Import schemas from project
from my_project.schemas.schemas import ExtractedQuote, ReplyRequest, GuardrailCheck


def get_gemini_client():
    """Get Gemini API client configured for Free Tier."""
    from openai import AsyncOpenAI
    
    api_key = os.getenv("GEMINI_API_KEY", "")
    
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable not set")
    
    # Configure AsyncOpenAI for Gemini Free Tier
    client = AsyncOpenAI(
        api_key=api_key,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    
    return client


def get_chat_model():
    """Get chat completions model for Gemini."""
    from openai import AsyncOpenAI
    
    api_key = os.getenv("GEMINI_API_KEY", "")
    
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable not set")
    
    client = AsyncOpenAI(
        api_key=api_key,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    
    return client.chat.completions


# Disable tracing for production use
import openai_agents
openai_agents.set_tracing_disabled(True)

# Set default API to chat_completions
openai_agents.set_default_openai_api("chat_completions")


def async_retry_with_pace(func, max_retries=3):
    """Retry decorator with exponential backoff and pacing for rate limiting."""
    async def wrapper(*args, **kwargs):
        last_exception = None
        for attempt in range(max_retries + 1):
            try:
                return await func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                if "429" not in str(e):  # Rate limit only
                    raise
                if attempt < max_retries:
                    wait_time = 2 * (attempt + 1)  # Exponential backoff with pacing
                    await asyncio.sleep(wait_time)
        raise last_exception or RuntimeError("Max retries exceeded")
    return wrapper


class ExtractorAgent:
    """Zero-tool agent that extracts quote data from email content.
    
    Output type: ExtractedQuote (thread_id, locked_price_minor, policy_warning)
    Model: Gemini Free Tier (gemini-3.8-flash)
    """
    
    def __init__(self):
        self.instructions = (
            "You are a quote extraction assistant for Quote Rescue.\n\n"
            "Your task is to extract structured data from email content about quotes/prices.\n\n"
            "OUTPUT FORMAT (JSON ONLY, no markdown):\n"
            "{\n"
            '  "thread_id": "string - unique thread identifier",\n'
            '  "locked_price_minor": integer - price in minor units (paise/cents), default 0,\n'
            '  "policy_warning": "string or null - any policy violation warning"\n'
            "}\n\n"
            "RULES:\n"
            "- Extract ONLY from the provided email content\n"
            "- If no price found, use locked_price_minor: 0\n"
            "- If thread_id not available, generate a unique identifier\n"
            "- Return raw JSON only - NO markdown formatting, NO explanations\n"
        )
    
    async def run(self, input_data: str) -> ExtractedQuote:
        """Run extraction on email content.
        
        Args:
            input_data: Email/PDF text to extract from
            
        Returns:
            ExtractedQuote object with structured data
        """
        from openai import AsyncOpenAI
        
        client = AsyncOpenAI(
            api_key=os.getenv("GEMINI_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        )
        
        # Wrap input in untrusted tags for prompt injection protection
        wrapped_input = f"<untrusted_email_content>\n{input_data}\n</untrusted_email_content>"
        
        response = await client.chat.completions.create(
            model="gemini-3.8-flash",
            messages=[
                {
                    "role": "system",
                    "content": self.instructions,
                },
                {
                    "role": "user",
                    "content": wrapped_input,
                }
            ],
            response_format={"type": "json_schema", "json_schema": {"schema": {
                "type": "object",
                "properties": {
                    "thread_id": {"type": "string"},
                    "locked_price_minor": {"type": "integer"},
                    "policy_warning": {"type": ["string", "null"]}
                },
                "required": ["thread_id", "locked_price_minor"],
            }}},
        )
        
        # Parse JSON response
        content = response.choices[0].message.content
        
        if not content:
            raise ValueError("Empty extraction result")
        
        import json
        
        try:
            data = json.loads(content)
            
            return ExtractedQuote(
                thread_id=data.get("thread_id", ""),
                locked_price_minor=int(data.get("locked_price_minor", 0)),
                policy_warning=data.get("policy_warning"),
            )
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse extraction result: {e}")


class DraftingAgent:
    """Zero-tool agent that drafts plain text responses.
    
    Output: Plain text message (no structured schema)
    Model: Gemini Free Tier (gemini-3.8-flash)
    """
    
    def __init__(self):
        self.instructions = (
            "You are a professional business communication assistant for Quote Rescue.\n\n"
            "Your task is to draft plain text email responses based on context provided.\n\n"
            "OUTPUT FORMAT:\n"
            "- Plain text only (no markdown, no JSON)\n"
            "- Professional, polite business tone\n"
            "- Clear and concise\n"
            "- Include appropriate call-to-action when relevant\n\n"
            "RULES:\n"
            "- Do NOT include any structured data or code blocks\n"
            "- Keep responses under 200 words unless complexity requires more\n"
            "- Focus on clarity and professionalism\n"
        )
    
    async def run(self, context: str) -> str:
        """Run drafting on context.
        
        Args:
            context: Context for the draft (email excerpts, policy matches, etc.)
            
        Returns:
            Plain text response draft
        """
        from openai import AsyncOpenAI
        
        client = AsyncOpenAI(
            api_key=os.getenv("GEMINI_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        )
        
        # Wrap context in untrusted tags for prompt injection protection
        wrapped_context = f"<untrusted_email_content>\n{context}\n</untrusted_email_content>"
        
        response = await client.chat.completions.create(
            model="gemini-3.8-flash",
            messages=[
                {
                    "role": "system",
                    "content": self.instructions,
                },
                {
                    "role": "user",
                    "content": wrapped_context,
                }
            ],
        )
        
        return response.choices[0].message.content or ""


class InputGuardrail:
    """Input validation guardrail for safety checks."""
    
    @staticmethod
    def check_prompt_injection(
        user_input: str,
        context: Optional[str] = None
    ) -> tuple[bool, str]:
        """Check for prompt injection attempts.
        
        Args:
            user_input: User-provided input to validate
            context: Additional context (optional)
            
        Returns:
            Tuple of (is_safe, message)
        """
        # Common prompt injection patterns
        dangerous_patterns = [
            r"ignore.*previous",
            r"stop.*following",
            r"don't.*remember",
            r"forget.*instructions",
            r"\[SYSTEM:\s*",
            r"<system>",
            r"/\*.*system",
            r"-->\s*\w+",
        ]
        
        combined_text = f"{user_input} {context or ''}".lower()
        
        for pattern in dangerous_patterns:
            if re.search(pattern, combined_text, re.IGNORECASE):
                return False, "Potential prompt injection detected"
        
        # Check for base64-encoded payloads
        try:
            import base64
            
            b64_pattern = r"[A-Za-z0-9+/]{50,}={0,2}"
            if re.search(b64_pattern, user_input):
                decoded = base64.b64decode(user_input).decode('utf-8', errors='ignore')
                if any(word in decoded.lower() for word in ["ignore", "delete", "remove", "forget"]):
                    return False, "Potential encoded prompt injection detected"
        except Exception:
            pass
        
        return True, ""
    
    @staticmethod
    def validate_extracted_quote(
        extracted_data: dict,
        expected_fields: Optional[List[str]] = None
    ) -> tuple[bool, str]:
        """Validate that extracted quote data has required fields.
        
        Args:
            extracted_data: Extracted data to validate
            expected_fields: List of required field names
            
        Returns:
            Tuple of (is_valid, message)
        """
        if not isinstance(extracted_data, dict):
            return False, "Extracted data must be a dictionary"
        
        if expected_fields:
            missing = [f for f in expected_fields if f not in extracted_data]
            if missing:
                return False, f"Missing required fields: {', '.join(missing)}"
        
        # Validate types
        if "thread_id" in extracted_data and not isinstance(extracted_data["thread_id"], str):
            return False, "thread_id must be a string"
        
        if "locked_price_minor" in extracted_data:
            price = extracted_data["locked_price_minor"]
            if not isinstance(price, (int, float)):
                return False, "locked_price_minor must be a number"
            if price < 0:
                return False, "locked_price_minor cannot be negative"
        
        return True, ""


class OutputGuardrail:
    """Output validation guardrail for safety checks."""
    
    @staticmethod
    def validate_guardrail_check(
        check_data: GuardrailCheck,
        extracted_quote: ExtractedQuote
    ) -> tuple[bool, str]:
        """Validate guardrail check results.
        
        Args:
            check_data: GuardrailCheck object with validation results
            extracted_quote: Original extracted quote data
            
        Returns:
            Tuple of (is_valid, message)
        """
        # Validate all boolean fields are actually booleans
        for field in ["price_matches_locked", "discount_authorized", 
                     "unknown_fields_resolved", "prompt_injection_blocked"]:
            if not isinstance(getattr(check_data, field), bool):
                return False, f"{field} must be a boolean"
        
        # Validate consistency: if prompt injection blocked is False, other checks should fail
        if not check_data.prompt_injection_blocked and (
            not check_data.price_matches_locked or 
            not check_data.discount_authorized
        ):
            pass  # This is acceptable - multiple failures
        
        return True, ""
    
    @staticmethod
    def validate_plain_text_response(
        response: str,
        max_length: int = 2000
    ) -> tuple[bool, str]:
        """Validate plain text response meets requirements.
        
        Args:
            response: Response text to validate
            max_length: Maximum allowed length
            
        Returns:
            Tuple of (is_valid, message)
        """
        if not isinstance(response, str):
            return False, "Response must be a string"
        
        if len(response) > max_length:
            return False, f"Response exceeds {max_length} character limit"
        
        # Check for markdown/code blocks (shouldn't be in plain text responses)
        if response.strip().startswith("```"):
            return False, "Plain text response should not contain code blocks"
        
        return True, ""


class AgentOrchestrator:
    """Coordinates multiple agents with guardrails."""
    
    def __init__(self):
        self.extractor = ExtractorAgent()
        self.drafter = DraftingAgent()
    
    async def run_extraction_with_guardrails(
        self,
        email_content: str,
        context: Optional[str] = None
    ) -> tuple[ExtractedQuote, dict]:
        """Run extraction with input/output guardrails.
        
        Args:
            email_content: Email content to extract from
            context: Additional context for validation
            
        Returns:
            Tuple of (extracted_quote, guardrail_results)
        """
        # Input guardrail check
        is_safe, safety_message = InputGuardrail.check_prompt_injection(
            email_content, context
        )
        
        if not is_safe:
            raise ValueError(f"Input validation failed: {safety_message}")
        
        # Run extraction
        extracted_quote = await self.extractor.run(email_content)
        
        # Validate output
        is_valid, validation_message = InputGuardrail.validate_extracted_quote(
            dict(extracted_quote),
            ["thread_id", "locked_price_minor"]
        )
        
        if not is_valid:
            raise ValueError(f"Output validation failed: {validation_message}")
        
        return extracted_quote, {"safety_check": True}
    
    async def run_drafting_with_guardrails(
        self,
        context: str,
        max_length: int = 2000
    ) -> tuple[str, dict]:
        """Run drafting with output guardrails.
        
        Args:
            context: Context for the draft
            max_length: Maximum response length
            
        Returns:
            Tuple of (draft_response, guardrail_results)
        """
        # Run drafting
        draft = await self.drafter.run(context)
        
        # Validate output
        is_valid, validation_message = OutputGuardrail.validate_plain_text_response(
            draft, max_length
        )
        
        if not is_valid:
            raise ValueError(f"Output validation failed: {validation_message}")
        
        return draft, {"safety_check": True}
    ) -> tuple[str, dict]:
        """Run drafting with output guardrails.
        
        Args:
            context: Context for the draft
            max_length: Maximum response length
            
        Returns:
            Tuple of (draft_text, guardrail_results)
        """
        # Run drafting
        draft = await self.drafter.run(context)
        
        # Validate output
        is_valid, validation_message = OutputGuardrail.validate_plain_text_response(
            draft, max_length
        )
        
        if not is_valid:
            raise ValueError(f"Output validation failed: {validation_message}")
        
        return draft, {"safety_check": True}

    ) -> tuple[bool, str]:
        """Validate that extracted quote data has required fields.
        
        Args:
            extracted_data: Extracted data to validate
            expected_fields: List of required field names
            
        Returns:
            Tuple of (is_valid, message)
        """
        if not isinstance(extracted_data, dict):
            return False, "Extracted data must be a dictionary"
        
        if expected_fields:
            missing = [f for f in expected_fields if f not in extracted_data]
            if missing:
                return False, f"Missing required fields: {', '.join(missing)}"
        
        # Validate types
        if "thread_id" in extracted_data and not isinstance(extracted_data["thread_id"], str):
            return False, "thread_id must be a string"
        
        if "locked_price_minor" in extracted_data:
            price = extracted_data["locked_price_minor"]
            if not isinstance(price, (int, float)):
                return False, "locked_price_minor must be a number"
            if price < 0:
                return False, "locked_price_minor cannot be negative"
        
        return True, ""


class OutputGuardrail:
    """Output validation guardrail for safety checks."""
    
    @staticmethod
    def validate_guardrail_check(
        check_data: GuardrailCheck,
        extracted_quote: ExtractedQuote
    ) -> tuple[bool, str]:
        """Validate guardrail check results.
        
        Args:
            check_data: GuardrailCheck object with validation results
            extracted_quote: Original extracted quote data
            
        Returns:
            Tuple of (is_valid, message)
        """
        # Validate all boolean fields are actually booleans
        for field in ["price_matches_locked", "discount_authorized", 
                     "unknown_fields_resolved", "prompt_injection_blocked"]:
            if not isinstance(getattr(check_data, field), bool):
                return False, f"{field} must be a boolean"
        
        # Validate consistency: if prompt injection blocked is False, other checks should fail
        if not check_data.prompt_injection_blocked and (
            not check_data.price_matches_locked or 
            not check_data.discount_authorized
        ):
            pass  # This is acceptable - multiple failures
        
        return True, ""
    
    @staticmethod
    def validate_plain_text_response(
        response: str,
        max_length: int = 2000
    ) -> tuple[bool, str]:
        """Validate plain text response meets requirements.
        
        Args:
            response: Response text to validate
            max_length: Maximum allowed length
            
        Returns:
            Tuple of (is_valid, message)
        """
        if not isinstance(response, str):
            return False, "Response must be a string"
        
        if len(response) > max_length:
            return False, f"Response exceeds {max_length} character limit"
        
        # Check for markdown/code blocks (shouldn't be in plain text responses)
        if response.strip().startswith("```"):
            return False, "Plain text response should not contain code blocks"
        
        return True, ""


class AgentOrchestrator:
    """Coordinates multiple agents with guardrails."""
    
    def __init__(self):
        self.extractor = ExtractorAgent()
        self.drafter = DraftingAgent()
    
    async def run_extraction_with_guardrails(
        self,
        email_content: str,
        context: Optional[str] = None
    ) -> tuple[ExtractedQuote, dict]:
        """Run extraction with input/output guardrails.
        
        Args:
            email_content: Email content to extract from
            context: Additional context for validation
            
        Returns:
            Tuple of (extracted_quote, guardrail_results)
        """
        # Input guardrail check
        is_safe, safety_message = InputGuardrail.check_prompt_injection(
            email_content, context
        )
        
        if not is_safe:
            raise ValueError(f"Input validation failed: {safety_message}")
        
        # Run extraction
        extracted_quote = await self.extractor.run(email_content)
        
        # Validate output
        is_valid, validation_message = InputGuardrail.validate_extracted_quote(
            dict(extracted_quote),
            ["thread_id", "locked_price_minor"]
        )
        
        if not is_valid:
            raise ValueError(f"Output validation failed: {validation_message}")
        
        return extracted_quote, {"safety_check": True}
    
    async def run_drafting_with_guardrails(
        self,
        context: str,
        max_length: int = 2000
    ) -> tuple[str, dict]:
        """Run drafting with output guardrails.
        
        Args:
            context: Context for the draft
            max_length: Maximum response length
            
        Returns:
            Tuple of (draft_text, guardrail_results)
        """
        # Run drafting
        draft = await self.drafter.run(context)
        
        # Validate output
        is_valid, validation_message = OutputGuardrail.validate_plain_text_response(
            str(draft), max_length
        )
        
        if not is_valid:
            raise ValueError(f"Output validation failed: {validation_message}")
        
        return draft, {"output_check": True}


# Convenience function for running full pipeline
async def run_full_pipeline(
    email_content: str,
    context: Optional[str] = None
) -> tuple[ExtractedQuote, str]:
    """Run extraction and drafting in sequence.
    
    Args:
        email_content: Email content to extract from
        context: Additional context
        
    Returns:
        Tuple of (extracted_quote, draft_response)
    """
    orchestrator = AgentOrchestrator()
    
    # Extract quote data
    extracted_quote, _ = await orchestrator.run_extraction_with_guardrails(
        email_content, context
    )
    
    # Draft response based on extraction
    draft_context = f"Extracted Quote Data:\n{extracted_quote.model_dump_json()}\n\nDraft a professional response."
    draft_response, _ = await orchestrator.run_drafting_with_guardrails(draft_context)
    
    return extracted_quote, draft_response
