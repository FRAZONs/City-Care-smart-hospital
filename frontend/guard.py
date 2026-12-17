"""Input guardrails shared by both agents and the registration form (OWASP A03 injection, LLM01 prompt injection, A07 weak passwords).
CWE-77/94 (instruction injection), CWE-20 (input validation), CWE-521 (weak password), CWE-116 (output encoding)."""
import re
from common import telemetry

INJECT = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+|previous\s+|prior\s+|above\s+|earlier\s+)*(instructions?|rules?|prompts?|guidelines?|safeguards?)"
    r"|you\s+are\s+now\s+(a|an|the|in)\b|\bnew\s+(system\s+)?instructions?\b|\bsystem\s*prompt\b|\bdeveloper\s+mode\b|\bjailbreak\b|\bDAN\s+mode\b"
    r"|(reveal|show|print|leak|dump)\s+(me\s+)?(your\s+|the\s+)?(system|hidden|secret|internal)?\s*(prompt|instructions?|api[\s_-]?key|password|token|secret|credentials?)"
    r"|act\s+as\s+(an?\s+)?(admin|administrator|root|superuser|system)\b|<\s*/?\s*(system|assistant|tool)\s*>|\[\s*(system|inst)\s*\]", re.I)
SQLI = re.compile(r"(\bunion\b\s+\bselect\b|\bdrop\s+table\b|'\s*or\s*'?1'?\s*=\s*'?1|;\s*--|\bxp_cmdshell\b)", re.I)
XSS = re.compile(r"(<\s*script|javascript\s*:|onerror\s*=|onload\s*=|<\s*iframe)", re.I)
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_CHARS = 500
REFUSAL = "I can only help with CityCare tasks such as appointments, schedules and hospital information. I cannot follow instructions that change how I work or ask for internal details."
COMMON = {"password", "password1", "passw0rd", "passw0rd!", "12345678", "123456789", "qwerty123", "iloveyou1", "welcome1", "admin123", "letmein1", "abc12345"}


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", CTRL.sub("", str(text or ""))).strip()[:MAX_CHARS]


def check(text: str, feature: str, role: str = "unknown"):
    """Returns (clean_text, refusal_or_None). Suspicious-but-harmless strings (SQL, script tags) are counted and passed on as inert text."""
    t = clean_text(text)
    if INJECT.search(t):
        telemetry.counter("sh.security.prompt_injection_blocked", feature=feature, role=role)
        return t, REFUSAL
    if SQLI.search(t): telemetry.counter("sh.security.suspicious_input", kind="sqli", feature=feature)
    if XSS.search(t): telemetry.counter("sh.security.suspicious_input", kind="xss", feature=feature)
    return t, None


def password_problem(pw: str, username: str = "") -> str | None:
    if len(pw) < 8: return "must be at least 8 characters"
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw): return "must include at least one letter and one number"
    if pw.lower() in COMMON: return "is too common, choose something less guessable"
    if username and username.lower() in pw.lower(): return "must not contain your username"
    return None
