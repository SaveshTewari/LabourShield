"""UI strings. English is the only reviewed-complete language in V0.1.
Afrikaans/isiZulu catalogs are prepared as empty shells: UI must disclose
English fallback rather than machine-claim translations (spec section 3).
"""
STRINGS = {
    "en": {
        "app_title": "Labour Shield",
        "prototype_banner": "Synthetic data only, even after unlocking. Single-user prototype without role-based access controls. Not legal advice.",
        "solve_problem": "Solve a workplace problem",
        "check_contract": "Check a contract or policy",
        "check_pay": "Check pay and hours",
        "handle_complaint": "Handle an employee complaint",
        "ccma_notice": "I received a CCMA notice",
        "review_case": "Review a case",
        "create_document": "Create a document",
        "todays_actions": "Today's actions",
        "unknown": "I don't know",
        "draft_label": "DRAFT — NOT SIGNED — REVIEW REQUIRED",
        "english_fallback": "This screen is in English. Other languages are not yet reviewed.",
    },
    "af": {},  # prepared, not enabled until professionally reviewed
    "zu": {},  # prepared, not enabled until professionally reviewed
}

ENABLED_LANGUAGES = ("en",)


def t(key: str, lang: str = "en") -> str:
    if lang not in ENABLED_LANGUAGES:
        lang = "en"
    return STRINGS[lang].get(key) or STRINGS["en"].get(key, key)
