from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any


ZONE_ORDER = ("costeno", "paisa", "rolo", "pastuso", "caleno", "llanero")

SHORT_AMBIGUOUS_LENGTH = 2

ZONE_LABELS = {
    "costeno": "Costeño",
    "paisa": "Paisa",
    "rolo": "Rolo",
    "pastuso": "Pastuso",
    "caleno": "Caleño",
    "llanero": "Llanero",
}


def load_database(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def save_database(path: Path, database: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(database, file, ensure_ascii=False, indent=2)
        file.write("\n")


def get_zones(database: dict[str, Any] | None = None) -> list[dict[str, str]]:
    if database and database.get("zones"):
        return database["zones"]

    return [{"id": zone_id, "name": label} for zone_id, label in ZONE_LABELS.items()]


def normalize_text(value: str) -> str:
    lowered = value.lower().strip()
    decomposed = unicodedata.normalize("NFD", lowered)
    without_marks = "".join(
        char for char in decomposed if unicodedata.category(char) != "Mn"
    )
    cleaned = re.sub(r"[^\w\s']", " ", without_marks, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def list_dictionary(
    database: dict[str, Any], zone: str = "all", query: str = ""
) -> list[dict[str, Any]]:
    normalized_query = normalize_text(query)
    normalized_zone = zone if zone in ZONE_ORDER else "all"
    results: list[dict[str, Any]] = []

    for term in database.get("terms", []):
        term_zones = term.get("zones", [])
        if normalized_zone != "all" and normalized_zone not in term_zones:
            continue

        searchable = " ".join(
            [
                term.get("slang", ""),
                term.get("standard", ""),
                term.get("meaning", ""),
                " ".join(term.get("variants", [])),
                " ".join(term.get("tags", [])),
            ]
        )
        if normalized_query and normalized_query not in normalize_text(searchable):
            continue

        results.append(term)

    return sorted(results, key=lambda item: (item.get("slang", ""), item.get("id", "")))


def translate_text(
    text: str, selected_zone: str, database: dict[str, Any]
) -> dict[str, Any]:
    normalized_zone = selected_zone if selected_zone in ZONE_ORDER else "auto"
    normalized_input = normalize_text(text)

    if not normalized_input:
        return {
            "original": text,
            "translated": "",
            "selectedZone": normalized_zone,
            "detectedZone": None,
            "confidence": 0,
            "matches": [],
            "notes": ["Escribe o dicta una frase para traducir."],
        }

    detection = detect_zone(text, database)
    active_zone = detection["zone"] if normalized_zone == "auto" else normalized_zone

    candidate_terms = database.get("terms", [])
    if normalized_zone != "auto":
        candidate_terms = [
            term for term in candidate_terms if active_zone in term.get("zones", [])
        ]

    translated = text
    matches: list[dict[str, Any]] = []

    for term in sorted(candidate_terms, key=_longest_variant_length, reverse=True):
        variant = _find_matching_variant(normalize_text(translated), term)
        if not variant:
            continue

        sense = _select_sense(term, normalized_input, variant)
        if _should_skip_match(term, variant, sense):
            continue

        translated = _replace_variants(translated, term, sense["standard"])
        matches.append(
            {
                "slang": term.get("slang"),
                "variant": variant,
                "standard": sense["standard"],
                "meaning": sense["meaning"],
                "context": sense["name"],
                "reason": sense["reason"],
                "score": sense["score"],
                "matchedKeywords": sense["matchedKeywords"],
                "zones": term.get("zones", []),
            }
        )

    notes = []
    if not matches:
        notes.append(
            "No se encontraron jergas en la zona seleccionada. Prueba con deteccion automatica o agrega una nueva entrada."
        )

    return {
        "original": text,
        "translated": translated,
        "selectedZone": normalized_zone,
        "activeZone": active_zone,
        "detectedZone": detection["zone"],
        "detectedZoneName": ZONE_LABELS.get(detection["zone"], "Sin detectar"),
        "confidence": detection["confidence"],
        "zoneScores": detection["scores"],
        "matches": matches,
        "notes": notes,
    }


def detect_zone(text: str, database: dict[str, Any]) -> dict[str, Any]:
    normalized_input = normalize_text(text)
    scores = {zone_id: 0 for zone_id in ZONE_ORDER}

    for term in database.get("terms", []):
        variant = _find_matching_variant(normalized_input, term)
        if not variant:
            continue

        base_score = 8 if " " in variant else 5
        context_score = _best_context_score(term, normalized_input, variant)
        for zone_id in term.get("zones", []):
            if zone_id in scores:
                scores[zone_id] += base_score + context_score

    best_zone = max(scores, key=scores.get)
    best_score = scores[best_zone]

    if best_score == 0:
        return {"zone": None, "confidence": 0, "scores": scores}

    ordered_scores = sorted(scores.values(), reverse=True)
    margin = best_score - (ordered_scores[1] if len(ordered_scores) > 1 else 0)
    if margin == 0:
        confidence = min(55, 35 + best_score * 2)
        return {"zone": None, "confidence": confidence, "scores": scores}

    confidence = min(96, 45 + best_score * 5 + margin * 3)
    return {"zone": best_zone, "confidence": confidence, "scores": scores}


def add_term(database: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    zone = str(payload.get("zone", "")).strip()
    slang = str(payload.get("slang", "")).strip()
    standard = str(payload.get("standard", "")).strip()
    meaning = str(payload.get("meaning", "")).strip() or standard

    if zone not in ZONE_ORDER:
        raise ValueError("Selecciona una zona valida para guardar la jerga.")
    if not slang or not standard:
        raise ValueError("La jerga y la traduccion neutra son obligatorias.")

    normalized_slang = normalize_text(slang)
    for term in database.get("terms", []):
        if zone in term.get("zones", []) and normalize_text(term.get("slang", "")) == normalized_slang:
            raise ValueError("Esa jerga ya existe en la zona seleccionada.")

    variants = _coerce_list(payload.get("variants"))
    keywords = _coerce_list(payload.get("keywords"))
    examples = _coerce_list(payload.get("examples"))

    if slang not in variants:
        variants.insert(0, slang)

    term = {
        "id": _make_unique_id(database, zone, slang),
        "slang": slang,
        "variants": variants,
        "zones": [zone],
        "standard": standard,
        "meaning": meaning,
        "tags": _coerce_list(payload.get("tags")),
        "examples": examples,
        "contexts": [
            {
                "name": "personalizado",
                "keywords": keywords,
                "standard": standard,
                "meaning": meaning,
            }
        ],
    }
    database.setdefault("terms", []).append(term)
    return term


def _coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _make_unique_id(database: dict[str, Any], zone: str, slang: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", normalize_text(f"{zone}-{slang}")).strip("-")
    existing = {term.get("id") for term in database.get("terms", [])}
    candidate = base
    counter = 2
    while candidate in existing:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def _longest_variant_length(term: dict[str, Any]) -> int:
    return max((len(normalize_text(variant)) for variant in _term_variants(term)), default=0)


def _term_variants(term: dict[str, Any]) -> list[str]:
    variants = [term.get("slang", ""), *term.get("variants", [])]
    unique: list[str] = []
    seen: set[str] = set()
    for variant in variants:
        cleaned = str(variant).strip()
        normalized = normalize_text(cleaned)
        if cleaned and normalized not in seen:
            unique.append(cleaned)
            seen.add(normalized)
    return unique


def _find_matching_variant(normalized_input: str, term: dict[str, Any]) -> str | None:
    for variant in sorted(_term_variants(term), key=len, reverse=True):
        normalized_variant = normalize_text(variant)
        if not normalized_variant:
            continue
        pattern = rf"(?<!\w){re.escape(normalized_variant)}(?!\w)"
        if re.search(pattern, normalized_input, flags=re.IGNORECASE):
            return variant
    return None


def _select_sense(
    term: dict[str, Any], normalized_input: str, variant: str | None = None
) -> dict[str, Any]:
    contexts = term.get("contexts") or []
    if not contexts:
        return {
            "name": "general",
            "standard": term.get("standard", ""),
            "meaning": term.get("meaning", term.get("standard", "")),
            "reason": "significado general de la entrada",
            "score": 0,
            "matchedKeywords": [],
        }

    scored_contexts = []
    for context in contexts:
        score, matched_keywords = _context_score(
            context.get("keywords", []), normalized_input, variant
        )
        priority = int(context.get("priority", 0) or 0)
        scored_contexts.append((score, priority, matched_keywords, context))

    best_score, _, matched_keywords, best_context = max(
        scored_contexts, key=lambda item: (item[0], item[1])
    )
    if matched_keywords:
        reason = f"contexto detectado por: {', '.join(matched_keywords[:4])}"
    elif best_score > 0:
        reason = "palabras cercanas sugieren este sentido"
    else:
        reason = "sin pistas fuertes de contexto; se uso el sentido principal"

    return {
        "name": best_context.get("name", "general"),
        "standard": best_context.get("standard", term.get("standard", "")),
        "meaning": best_context.get("meaning", term.get("meaning", "")),
        "reason": reason,
        "score": best_score,
        "matchedKeywords": matched_keywords,
    }


def _best_context_score(
    term: dict[str, Any], normalized_input: str, variant: str | None = None
) -> int:
    scores = [
        _context_score(context.get("keywords", []), normalized_input, variant)[0]
        for context in term.get("contexts", [])
    ]
    return max(scores, default=0)


def _context_score(
    keywords: list[str], normalized_input: str, variant: str | None = None
) -> tuple[int, list[str]]:
    score = 0
    matched_keywords: list[str] = []
    normalized_variant = normalize_text(variant or "")
    variant_match = (
        re.search(rf"(?<!\w){re.escape(normalized_variant)}(?!\w)", normalized_input)
        if normalized_variant
        else None
    )

    for keyword in keywords:
        normalized_keyword = normalize_text(keyword)
        if not normalized_keyword:
            continue
        pattern = rf"(?<!\w){re.escape(normalized_keyword)}(?!\w)"
        keyword_match = re.search(pattern, normalized_input, flags=re.IGNORECASE)
        if not keyword_match:
            continue

        weight = 3 if " " in normalized_keyword else 1
        if variant_match:
            distance = min(
                abs(keyword_match.start() - variant_match.end()),
                abs(variant_match.start() - keyword_match.end()),
            )
            if distance <= 24:
                weight += 4
            elif distance <= 56:
                weight += 2

        score += weight
        matched_keywords.append(str(keyword))

    return score, matched_keywords


def _should_skip_match(term: dict[str, Any], variant: str, sense: dict[str, Any]) -> bool:
    normalized_variant = normalize_text(variant)
    if len(normalized_variant) <= SHORT_AMBIGUOUS_LENGTH and sense.get("score", 0) == 0:
        return True

    min_context_score = int(term.get("minContextScore", 0) or 0)
    return sense.get("score", 0) < min_context_score


def _replace_variants(text: str, term: dict[str, Any], replacement: str) -> str:
    updated = text
    for variant in sorted(_term_variants(term), key=len, reverse=True):
        pattern = rf"(?<!\w){re.escape(variant)}(?!\w)"
        updated = re.sub(pattern, replacement, updated, flags=re.IGNORECASE)
    updated = re.sub(r"\s{2,}", " ", updated)
    return updated.strip()
