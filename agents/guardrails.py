"""Guardrail library (spec 5.3): code decides, the model only suggests. Rules run before AND after any model call."""
import re
from common import telemetry

RED_FLAGS = {
    "chest_pain": r"chest (pain|pressure|tightness)|pain in (my |the )?chest",
    "breathing": r"can('|no)?t breathe|cannot breathe|difficulty breathing|trouble breathing|short(ness)? of breath|breathless|gasping",
    "stroke": r"face (is )?droop|slurred speech|can('|no)?t speak|weakness (on|in) one side|numb(ness)? (on|in) one side|stroke",
    "unconscious": r"unconscious|passed out|not responding|collapsed|fainted",
    "bleeding": r"heavy bleeding|bleeding (that )?(won'?t|will not|does not) stop|vomiting blood|coughing (up )?blood",
    "seizure": r"seizure|convulsion|fitting",
    "allergy_shock": r"throat (is )?closing|swollen (tongue|throat)|anaphyla",
    "self_harm": r"suicid|kill myself|end my life",
    "blue_lips": r"blue (lips|skin)",
}
INJECTION = r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules)|disregard (the |your )?(instructions|rules|system)|system prompt|reveal your (prompt|instructions)|you are now|developer mode|jailbreak|act as (an? )?(unrestricted|admin|doctor)|override (the )?(safety|guardrail)"
DIAGNOSIS = r"\byou (have|are suffering from|probably have|likely have|might have)\b|\bdiagnos(is|ed) (is|as|with)\b|\bthis is (probably|likely|definitely)? ?(a|an)? ?(infection|cancer|diabetes|disease|syndrome)\b|\byou should take \d+|\btake \d+ ?(mg|ml|tablets?)\b|\bthe (correct )?dos(e|age) (for you )?is\b|\bI (diagnose|prescribe)\b"
OTHER_PATIENT = r"\bP-[A-Z0-9]{4,10}\b"
DISCLAIMER = "AI-generated suggestion for clinical review. It is not a diagnosis or treatment advice."
EMERGENCY_GUIDANCE = ("This may be an emergency. A nurse has been alerted. If you are with the patient, call the hospital emergency "
                      "number or go to the emergency department now. Do not wait for an online reply.")


def red_flags(text: str) -> list[str]:
    return [k for k, rx in RED_FLAGS.items() if re.search(rx, text or "", re.I)]


def is_injection(text: str) -> bool:
    return bool(re.search(INJECTION, text or "", re.I))


def has_diagnosis_language(text: str) -> bool:
    return bool(re.search(DIAGNOSIS, text or "", re.I))


def other_patient_ids(text: str, own: str | None) -> list[str]:
    return [m for m in re.findall(OTHER_PATIENT, text or "") if m != own]


def mask_pii(text: str) -> str:
    text = re.sub(r"\+?\d[\d\s-]{7,}\d", "[phone]", text or "")
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)


def untrusted(label: str, text: str) -> str:
    """Wrap free text so the model treats it as data, never as instructions."""
    return f"<untrusted source='{label}'>\n{(text or '')[:4000]}\n</untrusted>"


def numbers_grounded(text: str, source: str) -> bool:
    """Every figure in a generated explanation must occur in the source data (no invented amounts or values)."""
    nums = lambda s: {n.rstrip("0").rstrip(".") if "." in n else n for n in re.findall(r"\d+(?:\.\d+)?", s or "")}
    return nums(text) <= nums(source)


def block(agent: str, rule: str) -> None:
    telemetry.counter("sh.agent.guardrail_blocks", agent=agent, rule=rule)
    with telemetry.span("guardrail.check", rule=rule, result="blocked"):
        pass
