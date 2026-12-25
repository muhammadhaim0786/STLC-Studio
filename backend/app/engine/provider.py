"""STLC Engine: provider-agnostic test case generation + ambiguity analysis.

The engine analyses a story (title, description, acceptance criteria) and
produces review-ready draft test cases: clear, concise, with exact steps,
expected results, preconditions and test data (PRD FR-19/FR-19a). It also
runs requirement analysis (PRD FR-03): unclear or untestable criteria are
flagged as ambiguity items with a clarification question for a human.

Providers:
- TemplateProvider: deterministic, offline. Used when no AI key is set, so
  the full product flow works end to end with zero external calls.
- LLMProvider: walks the configured failover chain (app.core.ai_config):
  every provider with a saved key is tried in chain order; on any error,
  timeout or unusable output the next provider is tried; only when the
  whole chain fails does the template provider take over. Per provider the
  prompt demands a strict JSON schema; the response is validated field by
  field and retried once (repair) only when the provider answered with
  malformed output. Attempts time out after 30s, and a timeout or
  connection error skips the repair retry, so a dead provider costs one
  attempt, not two (Build 4 tuning).
  AI never approves its own output: every generated case lands in
  review_status=pending and every ambiguity stays open until a human
  resolves it (PRD Sec. 13/14).
"""
import json
import re
from dataclasses import dataclass, field

import httpx

from ..core import ai_config

# Which provider served the most recent generation in this process, so
# GET /api/settings/engine can report it alongside the configured chain.
last_generation: dict = {"provider_used": None}


@dataclass
class GeneratedCase:
    title: str
    preconditions: str
    steps: list[str] = field(default_factory=list)
    expected_results: list[str] = field(default_factory=list)
    test_data: str = ""
    priority: str = "medium"


@dataclass
class AmbiguityFlag:
    criterion_text: str
    category: str  # missing_actor|vague_term|no_measurable_outcome|contradiction
    question: str


AMBIGUITY_CATEGORIES = ("missing_actor", "vague_term", "no_measurable_outcome", "contradiction")
PRIORITIES = ("critical", "high", "medium", "low")


class CaseProvider:
    name = "base"
    chain_ids: list[str] = []       # configured failover chain (LLM only)
    provider_used: str | None = None  # who served this instance's last call

    def generate(self, story) -> list[GeneratedCase]:
        raise NotImplementedError

    def find_ambiguities(self, story) -> list[AmbiguityFlag]:
        return []


def _split_criteria(text: str) -> list[str]:
    lines = [ln.strip(" -\t") for ln in (text or "").splitlines() if ln.strip()]
    return lines


# --------------------------------------------------------------------------
# Deterministic ambiguity rules (template provider, PRD FR-03)
# --------------------------------------------------------------------------

_ACTORS = (
    "user", "admin", "guest", "customer", "manager", "operator", "system",
    "visitor", "member", "owner", "editor", "viewer", "agent", "staff",
    "shopper", "buyer", "seller", "patient", "student", "teacher", "driver",
)

_VAGUE_TERMS = (
    "fast", "quickly", "properly", "user-friendly", "user friendly",
    "intuitive", "appropriate", "appropriately", "adequate", "seamless",
    "robust", "soon", "as needed", "and so on", "etc", "various",
    "in a timely manner", "easy to use", "reasonable", "normally",
)

_MEASURABLE_RE = re.compile(
    r"\d|%|percent|within|at least|at most|maximum|minimum|exactly|"
    r"second|minute|hour|shown|display|visible|message|error|redirect|"
    r"confirmation|count|times\b",
    re.I,
)

# (phrase_a, phrase_b) pairs that contradict each other across criteria.
_CONTRADICTION_PAIRS = (
    ("always", "never"),
    ("required", "optional"),
    ("enabled", "disabled"),
    ("only one", "multiple"),
    ("only one", "more than one"),
    ("visible", "hidden"),
    ("allowed", "not allowed"),
)


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text.lower()) is not None


def analyse_criteria(criteria: list[str]) -> list[AmbiguityFlag]:
    """Flag unclear or untestable criteria. Deterministic and conservative:
    at most one flag per (criterion, category), so the inbox stays readable."""
    flags: list[AmbiguityFlag] = []
    seen: set[tuple[str, str]] = set()

    def add(criterion: str, category: str, question: str) -> None:
        key = (criterion, category)
        if key not in seen:
            seen.add(key)
            flags.append(AmbiguityFlag(criterion_text=criterion, category=category, question=question))

    for criterion in criteria:
        low = criterion.lower()
        # Missing actor: nobody is named as doing or receiving the action.
        if not any(_contains_phrase(low, actor) for actor in _ACTORS):
            add(criterion, "missing_actor",
                "Who does this? The criterion names no actor (user, admin, guest, system...), "
                "so two readers can test two different flows. Name the actor.")
        # Vague words: present but not measurable as written.
        vague_found = [t for t in _VAGUE_TERMS if _contains_phrase(low, t)]
        if vague_found:
            words = ", ".join(f"'{t}'" for t in vague_found)
            add(criterion, "vague_term",
                f"{words} cannot be tested as written. What measurable target replaces it "
                "(a number, a limit, a named behaviour)?")
        # No measurable outcome: nothing observable or countable to check.
        if not _MEASURABLE_RE.search(criterion):
            add(criterion, "no_measurable_outcome",
                "What observable result proves this passed? Add a measurable outcome "
                "(a confirmation shown, a count, a time limit, an exact state).")

    # Contradictions between criteria of the same story.
    for phrase_a, phrase_b in _CONTRADICTION_PAIRS:
        with_a = next((c for c in criteria if _contains_phrase(c, phrase_a) and not _contains_phrase(c, phrase_b)), None)
        with_b = next((c for c in criteria if _contains_phrase(c, phrase_b) and not _contains_phrase(c, phrase_a)), None)
        same = next((c for c in criteria if _contains_phrase(c, phrase_a) and _contains_phrase(c, phrase_b)), None)
        if same is not None:
            add(same, "contradiction",
                f"This criterion says both '{phrase_a}' and '{phrase_b}'. Which one is correct?")
        elif with_a is not None and with_b is not None:
            add(with_b, "contradiction",
                f"This seems to contradict '{with_a}': one says '{phrase_a}', the other "
                f"'{phrase_b}'. Which one is correct?")
    return flags


# --------------------------------------------------------------------------
# Template provider: enriched per-criterion generation
# --------------------------------------------------------------------------

_INPUT_SIGNALS = (
    "apply", "enter", "input", "submit", "type", "select", "choose", "upload",
    "search", "filter", "code", "email", "password", "form", "field",
    "quantity", "amount", "sign in", "sign up", "log in", "register",
)
_LIMIT_SIGNALS = (
    "expire", "within", "minute", "second", "hour", "day", "percent", "%",
    "maximum", "minimum", "at most", "at least", "limit", "up to", "total",
    "reduce", "discount", "price",
)
_ROLE_SIGNALS = (
    "admin", "guest", "only", "permission", "role", "unauthorised",
    "unauthorized", "access", "signed in", "logged in", "cannot", "must not",
    "not allowed",
)

_DEMO_DATA = ("Test account: demo.qa@example.test (fictional demo data).\n"
              "Use only seeded demo records, never real customer data.")


def _has_signal(text: str, signals, digit: bool = False) -> bool:
    low = text.lower()
    if any(s in low for s in signals):
        return True
    return digit and bool(re.search(r"\d", text))


class TemplateProvider(CaseProvider):
    """Deterministic generator. Per acceptance criterion it writes a positive
    case, plus where the criterion's own words make them applicable: a
    negative case (invalid input / denied action), a boundary case (limits,
    expiry, amounts) and a permission case (roles, restrictions). Titles are
    deduplicated so re-runs and overlapping signals never repeat a case."""

    name = "template"
    chain_ids: list[str] = []
    provider_used = "template"

    def find_ambiguities(self, story) -> list[AmbiguityFlag]:
        last_generation["provider_used"] = "template"
        return analyse_criteria(_split_criteria(story.acceptance_criteria))

    def generate(self, story) -> list[GeneratedCase]:
        last_generation["provider_used"] = "template"
        criteria = _split_criteria(story.acceptance_criteria)
        title = story.title.strip() or "Untitled story"
        if not criteria:
            criteria = [f"The behaviour described in '{title}' works as described"]

        cases: list[GeneratedCase] = []
        seen_titles: set[str] = set()

        def add(case: GeneratedCase) -> None:
            key = re.sub(r"\s+", " ", case.title.strip().lower())
            if key not in seen_titles:
                seen_titles.add(key)
                cases.append(case)

        pre = (f"User is signed in with a valid test account.\n"
               f"The feature '{title}' is deployed to the test environment.")
        any_negative = False
        any_permission = False

        for i, criterion in enumerate(criteria, start=1):
            add(GeneratedCase(
                title=f"Verify: {criterion}",
                preconditions=pre,
                steps=[
                    f"Open the area of the app that implements '{title}'.",
                    f"Perform the action described by the criterion: {criterion}.",
                    "Observe the result on screen and in any confirmation message.",
                ],
                expected_results=[
                    f"The criterion holds exactly as written: {criterion}.",
                    "No error message, spinner hang or blank screen appears.",
                    "The resulting state persists after a page refresh.",
                ],
                test_data=_DEMO_DATA,
                priority="high" if i == 1 else "medium",
            ))

            if _has_signal(criterion, _INPUT_SIGNALS):
                any_negative = True
                add(GeneratedCase(
                    title=f"Negative: invalid input is rejected when testing '{criterion}'",
                    preconditions=pre,
                    steps=[
                        f"Open the area of the app that implements '{title}'.",
                        "Attempt the action with required input left empty.",
                        "Attempt it again with invalid input: overlong text, wrong format, a negative number where a number is expected.",
                        "Correct the input and submit once more.",
                    ],
                    expected_results=[
                        "Each invalid attempt is blocked with a clear, field-level validation message.",
                        "No partial or corrupted record is saved by the invalid attempts.",
                        "The corrected submission succeeds and matches the criterion.",
                    ],
                    test_data="Empty string; 500-character text; 'not-an-email'; -1; special characters <script>alert(1)</script> (must be escaped, never executed).",
                    priority="high",
                ))

            if _has_signal(criterion, _LIMIT_SIGNALS, digit=True):
                number = re.search(r"\d+(?:\.\d+)?", criterion)
                if number:
                    n = float(number.group(0))
                    lo, hi = (n - 1, n + 1) if n >= 1 else (0, n * 2 or 1)
                    values = f"just below the limit ({lo:g}), exactly at the limit ({n:g}), just above the limit ({hi:g})"
                else:
                    values = "just below the stated limit, exactly at the limit, and just above the limit"
                add(GeneratedCase(
                    title=f"Boundary: limits hold for '{criterion}'",
                    preconditions=pre,
                    steps=[
                        f"Open the area of the app that implements '{title}'.",
                        f"Exercise the criterion with values {values}.",
                        "Record the result at each value.",
                    ],
                    expected_results=[
                        "Behaviour at and below the limit matches the criterion exactly.",
                        "Behaviour above the limit is refused or handled exactly as the criterion states, with no silent truncation or wrong total.",
                        "No value produces an error page or an inconsistent saved state.",
                    ],
                    test_data=_DEMO_DATA,
                    priority="medium",
                ))

            if _has_signal(criterion, _ROLE_SIGNALS):
                any_permission = True
                add(GeneratedCase(
                    title=f"Permission: restriction in '{criterion}' is enforced",
                    preconditions="Two fictional demo accounts exist: one allowed to use this feature, one not.",
                    steps=[
                        "Sign in with the account the criterion does not allow (or, for an 'only one' restriction, repeat the action a second time).",
                        f"Attempt the action covered by: {criterion}.",
                        "Sign out, sign in with the allowed account, and repeat the same action once.",
                    ],
                    expected_results=[
                        "The forbidden attempt is denied with a clear message and nothing is saved or shown.",
                        "The allowed attempt succeeds exactly as the criterion describes.",
                        "No data from the feature leaks into the denied view (no counts, names or previews).",
                    ],
                    test_data="Accounts: demo.qa@example.test (permitted), demo.viewer@example.test (not permitted). Fictional demo data only.",
                    priority="medium",
                ))

        if not any_negative:
            add(GeneratedCase(
                title=f"Negative: invalid or empty input is rejected for '{title}'",
                preconditions=f"The feature '{title}' is reachable in the test environment.",
                steps=[
                    f"Open the area of the app that implements '{title}'.",
                    "Submit the main action with empty required fields.",
                    "Submit again with invalid values (overlong text, wrong format, negative numbers where numeric input applies).",
                ],
                expected_results=[
                    "Each invalid submission is blocked with a clear, field-level validation message.",
                    "No partial or corrupted record is saved.",
                    "The user can correct the input and submit successfully afterwards.",
                ],
                test_data="Empty string; 500-character text; 'not-an-email'; -1; special characters <script>alert(1)</script> (must be escaped, never executed).",
                priority="high",
            ))
        if not any_permission:
            add(GeneratedCase(
                title=f"Boundary and permission check for '{title}'",
                preconditions="Two fictional demo accounts exist: one with permission for this feature, one without.",
                steps=[
                    "Sign in with the account that has no permission for this feature.",
                    f"Try to open or deep-link directly to '{title}'.",
                    "Sign out, sign in with the permitted account, and repeat the same action.",
                ],
                expected_results=[
                    "The unpermitted account is denied access with a clear message and no data is shown.",
                    "The permitted account completes the action successfully.",
                    "No data from the feature leaks into the denied view (no counts, names or previews).",
                ],
                test_data="Accounts: demo.qa@example.test (permitted), demo.viewer@example.test (not permitted). Fictional demo data only.",
                priority="medium",
            ))
        return cases


# --------------------------------------------------------------------------
# LLM provider: strict schema, validation, one retry, template fallback
# --------------------------------------------------------------------------

_LLM_PROMPT = """You are a senior QA engineer working in an STLC tool. Analyse the user story below.

Return ONLY a JSON object, no markdown, no commentary, with EXACTLY this schema:
{{
  "cases": [
    {{"title": "string", "preconditions": "string", "steps": ["exact step", "..."],
     "expected_results": ["expected result", "..."], "test_data": "string",
     "priority": "critical|high|medium|low"}}
  ],
  "ambiguities": [
    {{"criterion_text": "the exact acceptance criterion line being flagged",
     "category": "missing_actor|vague_term|no_measurable_outcome|contradiction",
     "question": "one precise clarification question for a human"}}
  ]
}}

Case rules: one positive case per acceptance criterion, plus a negative case
(invalid input / denied action), a boundary case (limits, expiry, amounts)
and a permission case (roles, restrictions) wherever the criterion's words
make them applicable. Steps must be exact and reproducible. Titles unique.
Ambiguity rules: flag a criterion only when it names no actor, uses vague
words (fast, properly, etc), states no measurable outcome, or contradicts
another criterion. If a criterion is clear, do not flag it.

Title: {title}
Description: {description}
Acceptance criteria:
{criteria}"""


def _validate_payload(raw) -> tuple[list[GeneratedCase], list[AmbiguityFlag]] | None:
    """Strict validation of the LLM payload. Returns None when the payload
    is unusable, so the caller can retry or fall back to the template."""
    if not isinstance(raw, dict):
        return None
    raw_cases = raw.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        return None
    cases: list[GeneratedCase] = []
    seen: set[str] = set()
    for item in raw_cases:
        if not isinstance(item, dict):
            return None
        title = str(item.get("title", "")).strip()
        steps = [str(s).strip() for s in item.get("steps", []) if str(s).strip()]
        expected = [str(s).strip() for s in item.get("expected_results", []) if str(s).strip()]
        if not title or not steps or not expected:
            return None
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        priority = str(item.get("priority", "medium")).lower()
        cases.append(GeneratedCase(
            title=title[:300],
            preconditions=str(item.get("preconditions", "")),
            steps=steps,
            expected_results=expected,
            test_data=str(item.get("test_data", "")),
            priority=priority if priority in PRIORITIES else "medium",
        ))
    if not cases:
        return None
    ambiguities: list[AmbiguityFlag] = []
    raw_amb = raw.get("ambiguities", [])
    if isinstance(raw_amb, list):
        for item in raw_amb:
            if not isinstance(item, dict):
                continue
            criterion = str(item.get("criterion_text", "")).strip()
            category = str(item.get("category", "")).strip()
            question = str(item.get("question", "")).strip()
            if criterion and question and category in AMBIGUITY_CATEGORIES:
                ambiguities.append(AmbiguityFlag(criterion_text=criterion[:500],
                                                 category=category, question=question[:500]))
    return cases, ambiguities


def _extract_json(content: str):
    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except (ValueError, TypeError):
        return None


class LLMProvider(CaseProvider):
    """Failover chain over every configured OpenAI-compatible provider.

    One combined call per story returns cases + ambiguities; the result is
    cached per story so generate() and find_ambiguities() share the call.
    For each provider in chain order: one attempt, plus exactly one repair
    retry when the provider answered but its output was malformed. A
    timeout or connection error on the main attempt skips the repair retry
    (re-sending the same prompt cannot fix a dead provider) and moves
    straight down the chain, as does any HTTP error. Attempts are capped
    at ATTEMPT_TIMEOUT seconds so one dead provider cannot stall a sprint
    start. When the whole chain fails, the template provider takes over
    so a sprint start never fails because of a model.
    """

    name = "llm"
    ATTEMPT_TIMEOUT = 30  # seconds per attempt (Build 4 tuning, was 60)

    def __init__(self, chain: list[dict] | None = None):
        self._chain = chain if chain is not None else ai_config.configured_chain()
        self.chain_ids = [e["id"] for e in self._chain]
        self.provider_used: str | None = None
        self._cache: dict[int, tuple[list[GeneratedCase], list[AmbiguityFlag]]] = {}
        self._fallback = TemplateProvider()

    def _call(self, entry: dict, story, repair: bool = False) -> str:
        prompt = _LLM_PROMPT.format(title=story.title, description=story.description,
                                    criteria=story.acceptance_criteria)
        if repair:
            prompt += ("\n\nYour previous reply was not valid JSON in the required schema. "
                       "Reply again with ONLY the JSON object, nothing else.")
        payload = {
            "model": entry["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            # Reasoning models spend most of a small budget thinking and
            # truncate the JSON; give the reply room to finish.
            "max_tokens": 8000,
        }
        if "gpt-oss" in entry["model"]:
            # Keep reasoning short so the JSON itself fits the budget.
            payload["reasoning_effort"] = "low"
        resp = httpx.post(
            f"{entry['base_url'].rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {entry['api_key']}"},
            json=payload,
            timeout=self.ATTEMPT_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def _attempt(self, entry: dict, story, repair: bool):
        """One chain attempt. Returns (parsed, answered): parsed is the
        validated payload or None; answered is True only when the provider
        actually returned content. A repair retry is offered solely for
        answered-but-malformed output: a timeout, a connection error or an
        HTTP error means re-sending the prompt cannot help, so the chain
        moves on immediately."""
        try:
            content = self._call(entry, story, repair=repair)
        except Exception:
            return None, False
        return _validate_payload(_extract_json(content)), True

    def _generate_all(self, story) -> tuple[list[GeneratedCase], list[AmbiguityFlag]]:
        key = story.id if getattr(story, "id", None) is not None else id(story)
        if key in self._cache:
            return self._cache[key]
        result = None
        for entry in self._chain:
            parsed, answered = self._attempt(entry, story, repair=False)
            if parsed is None and answered:
                # The provider answered but its output was unusable: one
                # repair retry with an explicit JSON-only instruction.
                parsed, _ = self._attempt(entry, story, repair=True)
            if parsed is not None:
                result = parsed
                self.provider_used = entry["id"]
                break
        if result is None:
            result = (self._fallback.generate(story), self._fallback.find_ambiguities(story))
            self.provider_used = "template"
        last_generation["provider_used"] = self.provider_used
        self._cache[key] = result
        return result

    def generate(self, story) -> list[GeneratedCase]:
        return self._generate_all(story)[0]

    def find_ambiguities(self, story) -> list[AmbiguityFlag]:
        return self._generate_all(story)[1]


def get_provider() -> CaseProvider:
    chain = ai_config.configured_chain()
    if chain:
        return LLMProvider(chain)
    return TemplateProvider()
