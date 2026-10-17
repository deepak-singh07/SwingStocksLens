from __future__ import annotations

import re

# SEBI's integrated-filing taxonomy tags facts like
# <in-capmkt:RevenueFromOperations contextRef="OneD">731880000000</in-capmkt:RevenueFromOperations>
# One context per reporting period/instant; a filing repeats the same tag
# once per context it applies to (e.g. this quarter and year-to-date).
_FACT_RE_TEMPLATE = r'<{ns}:{tag}\b[^>]*\bcontextRef="([^"]+)"[^>]*>([^<]*)</{ns}:{tag}>'


def extract_facts(xml_text: str, tag: str, namespace: str = "in-capmkt") -> dict[str, float]:
    """All values of one XBRL tag in `xml_text`, keyed by their contextRef.

    Returns {} if the tag isn't present (a company not reporting a field
    that quarter, e.g. no borrowings) rather than raising -- same "missing
    value just doesn't contribute" approach as the rest of the app.
    """
    pattern = _FACT_RE_TEMPLATE.format(ns=re.escape(namespace), tag=re.escape(tag))
    facts = {}
    for context_ref, raw_value in re.findall(pattern, xml_text):
        raw_value = raw_value.strip()
        if not raw_value:
            continue
        try:
            facts[context_ref] = float(raw_value)
        except ValueError:
            continue
    return facts


def extract_fact(xml_text: str, tag: str, context: str, namespace: str = "in-capmkt") -> float | None:
    """The single value of `tag` for one context, or None if not reported."""
    return extract_facts(xml_text, tag, namespace).get(context)
