"""Reads a picture with Claude and suggests its details: title, tags, category and so on.

The admin upload page asks for a suggestion per image and fills its form with it; nothing here
saves anything. The server needs an ANTHROPIC_API_KEY, and each image read is billed to that account.
"""
import base64
import logging
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, create_model

from . import config, services
from .ai_prompt import INSTRUCTIONS, ISSUES, MAX_TAGS

log = logging.getLogger("describe")


class NotAvailable(Exception):
    """Every image would fail the same way (no key, no credit): stop, don't try the next one."""


class Busy(Exception):
    """Worth trying again in a moment."""


class Unreadable(Exception):
    """This one image got no usable answer."""


class Suggestion(BaseModel):
    title: str
    description: str
    category: str = Field(description="Category slug, or empty when none fits")
    tags: list[str]
    moods: list[str]
    kind: str
    people: bool = Field(description="A recognisable face: needs a signed release to sell as model released")
    location: str = Field(default="", description="Only when certain or in the uploader's note")
    event: str = ""
    issues: list[str] = Field(description="Reasons a person should look before this goes live")


def available() -> bool:
    return bool(config.ANTHROPIC_API_KEY)


@lru_cache(maxsize=1)
def _client():
    import anthropic  # loaded on first use: servers without a key never pay its memory

    # Below the 100 seconds after which a host's proxy may give up on the request.
    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=45.0, max_retries=1)


def _answer_model(slugs: list[str]) -> type[BaseModel]:
    """The exact shape Claude must answer in; it can only pick a category the site has."""
    category = (Literal[tuple(slugs)] | None) if slugs else None
    return create_model(
        "ImageDetails",
        title=(str, ...), description=(str, ...), category=(category, ...), tags=(list[str], ...),
        moods=(list[Literal[services.MOODS]], ...), kind=(Literal[services.KINDS], ...),
        people=(bool, ...), location=(str, ...), event=(str, ...), issues=(list[Literal[tuple(ISSUES)]], ...),
    )


def suggest(jpeg: bytes, categories: list[tuple[str, str]], note: str = "") -> Suggestion:
    """Ask Claude about one small JPEG. `categories` is (slug, name); `note` is the uploader's own hint."""
    if not available():
        raise NotAvailable("AI details are not set up: the server needs an ANTHROPIC_API_KEY")
    import anthropic

    lines = ["Categories (slug: name):", *(f"{slug}: {name}" for slug, name in categories)]
    if note.strip():
        lines += ["", "The uploader's note about this batch (it may not fit every picture):", note.strip()[:500]]
    try:
        reply = _client().beta.messages.parse(
            model=config.AI_MODEL,
            max_tokens=8000,
            system=INSTRUCTIONS,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(jpeg).decode()}},
                {"type": "text", "text": "\n".join(lines)},
            ]}],
            output_format=_answer_model([slug for slug, _ in categories]),
            output_config={"effort": "low"},
            # If the model's safety check declines a harmless picture, another Claude model gets a try.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except ValidationError as e:
        raise Unreadable("The AI's answer was cut short. Try again") from e
    except anthropic.AuthenticationError as e:
        raise NotAvailable("Claude did not accept the server's ANTHROPIC_API_KEY") from e
    except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.RequestTimeoutError,
            anthropic.ConflictError, anthropic.APIConnectionError) as e:
        log.warning("Claude is busy or unreachable: %s", type(e).__name__)
        raise Busy("The AI is busy right now. Try again in a minute") from e
    except anthropic.APIStatusError as e:
        # No credit, no access to the model, a wrong model name: the same for every image.
        log.error("Claude refused the request (%s): %s", e.status_code, e.message)
        body = e.body if isinstance(e.body, dict) else {}
        error = body.get("error")
        reason = error.get("message") if isinstance(error, dict) else None
        raise NotAvailable(f"Claude refused the request: {str(reason or e.message)[:200]}") from e

    usage = reply.usage
    log.info("described by %s: %s tokens in, %s out, %s", reply.model, usage.input_tokens, usage.output_tokens,
             reply.stop_reason)
    if reply.stop_reason == "refusal":
        raise Unreadable("The AI declined to describe this image. Fill it in by hand")
    if reply.stop_reason != "end_turn" or reply.parsed_output is None:
        raise Unreadable("The AI gave no usable answer. Try again")
    return _tidy(reply.parsed_output)


def _tidy(a) -> Suggestion:
    """Fit the answer to the same limits as the upload form."""
    title = " ".join(a.title.split())[:200].rstrip()
    if len(title) < 3:
        raise Unreadable("The AI gave no usable answer. Try again")
    return Suggestion(
        title=title, description=" ".join(a.description.split()), category=a.category or "",
        tags=services.clean_tags(",".join(a.tags))[:MAX_TAGS], moods=services.clean_moods(list(a.moods)),
        kind=a.kind, people=a.people,
        location=" ".join(a.location.split())[:120], event=" ".join(a.event.split())[:120],
        issues=[ISSUES[i] for i in dict.fromkeys(a.issues)],
    )
