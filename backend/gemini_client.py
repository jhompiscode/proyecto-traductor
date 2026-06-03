from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Asegurar que podemos importar módulos hermanos
_backend_dir = Path(__file__).parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from translator import ZONE_LABELS, ZONE_ORDER, normalize_text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"
DEFAULT_MODEL = "gemini-2.5-flash"
API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiClientError(RuntimeError):
    """Raised when Gemini is configured but the request cannot be completed."""


def load_local_environment(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_ai_status() -> dict[str, Any]:
    load_local_environment()
    api_key = _get_api_key()
    return {
        "configured": bool(api_key),
        "model": _get_model(),
        "provider": "google-ai-studio",
        "envVars": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    }


def enhance_translation_with_ai(
    *,
    text: str,
    selected_zone: str,
    local_result: dict[str, Any],
    database: dict[str, Any],
    timeout: int = 18,
) -> dict[str, Any]:
    load_local_environment()
    api_key = _get_api_key()
    if not api_key:
        return _with_ai_metadata(local_result, used=False, configured=False)

    prompt = _build_translation_prompt(text, selected_zone, local_result, database)
    ai_payload = _generate_json(prompt=prompt, api_key=api_key, timeout=timeout)
    result = dict(local_result)

    translated = _clean_text(ai_payload.get("translated"))
    if translated:
        result["translated"] = translated

    detected_zone = _clean_zone(ai_payload.get("detectedZone"))
    if detected_zone:
        result["detectedZone"] = detected_zone
        result["detectedZoneName"] = ZONE_LABELS.get(detected_zone, detected_zone)

    confidence = _coerce_int(ai_payload.get("confidence"))
    if confidence is not None:
        result["confidence"] = max(0, min(98, confidence))

    ai_matches = _clean_matches(ai_payload.get("matches"))
    if ai_matches:
        result["matches"] = ai_matches

    suggestions = _clean_suggestions(ai_payload.get("suggestedTerms"), database)
    if suggestions:
        result["suggestedTerms"] = suggestions

    return _with_ai_metadata(result, used=True, configured=True)


def suggest_dictionary_terms(
    *,
    text: str,
    selected_zone: str,
    local_result: dict[str, Any],
    database: dict[str, Any],
    timeout: int = 18,
) -> list[dict[str, Any]]:
    result = enhance_translation_with_ai(
        text=text,
        selected_zone=selected_zone,
        local_result=local_result,
        database=database,
        timeout=timeout,
    )
    return result.get("suggestedTerms", [])


def _get_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""


def _get_model() -> str:
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _with_ai_metadata(
    result: dict[str, Any], *, used: bool, configured: bool, error: str | None = None
) -> dict[str, Any]:
    enriched = dict(result)
    enriched["ai"] = {
        "configured": configured,
        "used": used,
        "model": _get_model(),
        "provider": "google-ai-studio",
    }
    if error:
        enriched["ai"]["error"] = error
    return enriched


def _generate_json(*, prompt: str, api_key: str, timeout: int) -> dict[str, Any]:
    model = _get_model()
    endpoint = f"{API_BASE_URL}/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.15,
            "topP": 0.8,
            "0": "application/json",
        },
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise GeminiClientError(f"Gemini respondio con HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise GeminiClientError(f"No se pudo consultar Gemini: {error}") from error

    text = _extract_candidate_text(payload)
    if not text:
        raise GeminiClientError("Gemini no devolvio texto util.")

    return _parse_json_text(text)


def _extract_candidate_text(payload: dict[str, Any]) -> str:
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""

    parts = candidates[0].get("content", {}).get("parts", [])
    texts = [str(part.get("text", "")) for part in parts if part.get("text")]
    return "\n".join(texts).strip()


def _parse_json_text(value: str) -> dict[str, Any]:
    cleaned = value.strip()
    cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"```$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as error:
        raise GeminiClientError("Gemini no devolvio JSON valido.") from error

    if not isinstance(parsed, dict):
        raise GeminiClientError("Gemini devolvio una estructura JSON inesperada.")
    return parsed


def _build_translation_prompt(
    text: str,
    selected_zone: str,
    local_result: dict[str, Any],
    database: dict[str, Any],
) -> str:
    relevant_terms = _relevant_terms(text, selected_zone, database)
    prompt_data = {
        "input": text,
        "selectedZone": selected_zone,
        "knownZones": [{"id": zone_id, "name": ZONE_LABELS[zone_id]} for zone_id in ZONE_ORDER],
        "localTranslation": {
            "translated": local_result.get("translated", ""),
            "detectedZone": local_result.get("detectedZone"),
            "confidence": local_result.get("confidence", 0),
            "matches": local_result.get("matches", []),
        },
        "dictionaryFragment": relevant_terms,
    }

    return (
        "Eres un traductor experto en jerga colombiana regional. "
        "Mejora la traduccion a espanol neutro usando el contexto de la frase, "
        "sin cambiar nombres propios ni inventar significados sin evidencia. "
        "Si detectas una palabra coloquial que no esta en el diccionario, sugiere una entrada "
        "para revision humana, pero no la marques como segura. "
        "Responde solo JSON valido con esta forma exacta: "
        '{"translated":"...","detectedZone":"paisa|rolo|costeno|pastuso|caleno|llanero|null",'
        '"confidence":0,"matches":[{"slang":"...","variant":"...","standard":"...",'
        '"meaning":"...","context":"...","reason":"...","zones":["..."]}],'
        '"suggestedTerms":[{"slang":"...","standard":"...","meaning":"...",'
        '"zones":["..."],"tags":["..."],"contexts":[{"name":"...","keywords":["..."],'
        '"standard":"...","meaning":"..."}]}]}. '
        "Usa null si no puedes detectar zona. Limita suggestedTerms a maximo 5. "
        f"Datos:\n{json.dumps(prompt_data, ensure_ascii=False)}"
    )


def _relevant_terms(text: str, selected_zone: str, database: dict[str, Any]) -> list[dict[str, Any]]:
    normalized_input = normalize_text(text)
    selected = selected_zone if selected_zone in ZONE_ORDER else None
    relevant: list[dict[str, Any]] = []

    for term in database.get("terms", []):
        zones = term.get("zones", [])
        variants = [term.get("slang", ""), *term.get("variants", [])]
        normalized_variants = [normalize_text(str(variant)) for variant in variants]
        matches_text = any(
            variant and re.search(rf"(?<!\w){re.escape(variant)}(?!\w)", normalized_input)
            for variant in normalized_variants
        )
        matches_zone = selected and selected in zones
        if not matches_text and not matches_zone:
            continue

        relevant.append(
            {
                "slang": term.get("slang", ""),
                "variants": term.get("variants", [])[:8],
                "zones": zones,
                "standard": term.get("standard", ""),
                "meaning": term.get("meaning", ""),
                "contexts": term.get("contexts", [])[:4],
            }
        )
        if len(relevant) >= 28:
            break

    return relevant


def _clean_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _clean_zone(value: Any) -> str | None:
    if value is None:
        return None
    normalized = normalize_text(str(value))
    return normalized if normalized in ZONE_ORDER else None


def _coerce_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clean_matches(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []

    matches: list[dict[str, Any]] = []
    for raw_match in value[:12]:
        if not isinstance(raw_match, dict):
            continue
        slang = _clean_text(raw_match.get("slang"))
        standard = _clean_text(raw_match.get("standard"))
        if not slang or not standard:
            continue
        zones = [
            zone
            for zone in raw_match.get("zones", [])
            if isinstance(zone, str) and zone in ZONE_ORDER
        ]
        matches.append(
            {
                "slang": slang,
                "variant": _clean_text(raw_match.get("variant")) or slang,
                "standard": standard,
                "meaning": _clean_text(raw_match.get("meaning")) or standard,
                "context": _clean_text(raw_match.get("context")) or "contexto IA",
                "reason": _clean_text(raw_match.get("reason"))
                or "Gemini ajusto el sentido segun el contexto",
                "zones": zones,
                "source": "ai",
            }
        )
    return matches


def _clean_suggestions(value: Any, database: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []

    existing = {
        (normalize_text(term.get("slang", "")), zone)
        for term in database.get("terms", [])
        for zone in term.get("zones", [])
    }
    suggestions: list[dict[str, Any]] = []

    for raw_term in value[:5]:
        if not isinstance(raw_term, dict):
            continue
        slang = _clean_text(raw_term.get("slang"))
        standard = _clean_text(raw_term.get("standard"))
        meaning = _clean_text(raw_term.get("meaning")) or standard
        zones = [
            zone
            for zone in raw_term.get("zones", [])
            if isinstance(zone, str) and zone in ZONE_ORDER
        ]
        if not slang or not standard or not zones:
            continue
        if all((normalize_text(slang), zone) in existing for zone in zones):
            continue

        contexts = _clean_contexts(raw_term.get("contexts"), standard, meaning)
        suggestions.append(
            {
                "slang": slang,
                "standard": standard,
                "meaning": meaning,
                "zones": zones,
                "tags": _clean_string_list(raw_term.get("tags"))[:6],
                "contexts": contexts,
                "source": "ai-suggestion",
            }
        )

    return suggestions


def _clean_contexts(value: Any, standard: str, meaning: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return [
            {
                "name": "sugerido",
                "keywords": [],
                "standard": standard,
                "meaning": meaning,
            }
        ]

    contexts: list[dict[str, Any]] = []
    for raw_context in value[:3]:
        if not isinstance(raw_context, dict):
            continue
        contexts.append(
            {
                "name": _clean_text(raw_context.get("name")) or "sugerido",
                "keywords": _clean_string_list(raw_context.get("keywords"))[:10],
                "standard": _clean_text(raw_context.get("standard")) or standard,
                "meaning": _clean_text(raw_context.get("meaning")) or meaning,
            }
        )
    return contexts or _clean_contexts(None, standard, meaning)


def _clean_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_clean_text(item) for item in value if _clean_text(item)]
