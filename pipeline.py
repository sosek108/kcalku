import asyncio
import json
import os
import anthropic
from dotenv import load_dotenv

from nutrition_apis import lookup_ingredient
from prompts import EXTRACT_INGREDIENTS, EXTRACT_INGREDIENTS_STRICT, LLM_FALLBACK_MACRO

load_dotenv()

_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

_TEXT_MODEL = "claude-haiku-4-5"
_VISION_MODEL = "claude-sonnet-4-6"

# Source priority for display when ingredients come from mixed sources
_SOURCE_PRIORITY = {"llm_estimate": 0, "open_food_facts": 1, "usda": 2}


def _call_llm(system: str, user_text: str, image_b64: str | None, model: str) -> str:
    content: list = []
    if image_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64},
        })
    content.append({"type": "text", "text": user_text})

    msg = _client.messages.create(
        model=model,
        max_tokens=1024,
        system=system,
        messages=[{"role": "user", "content": content}],
    )
    return msg.content[0].text


def _parse_json_strict(text: str) -> dict:
    text = text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


def _extract_ingredients(raw_input: str, image_b64: str | None) -> dict:
    model = _VISION_MODEL if image_b64 else _TEXT_MODEL
    user_text = raw_input or "What meal is shown in this photo?"

    response = _call_llm(EXTRACT_INGREDIENTS, user_text, image_b64, model)
    try:
        return _parse_json_strict(response)
    except (json.JSONDecodeError, ValueError):
        # Retry with stricter prompt
        response = _call_llm(EXTRACT_INGREDIENTS_STRICT, user_text, image_b64, model)
        return _parse_json_strict(response)


async def _llm_fallback_macro(ingredient_name: str) -> tuple[dict, str]:
    prompt = LLM_FALLBACK_MACRO.format(ingredient_name=ingredient_name)
    response = _call_llm("", prompt, None, _TEXT_MODEL)
    try:
        data = _parse_json_strict(response)
    except (json.JSONDecodeError, ValueError):
        data = {"kcal": 0, "protein_g": 0, "carbs_g": 0, "fat_g": 0, "fibre_g": 0, "confidence": "low"}
    return data, data.get("confidence", "low")


async def process_meal(raw_input: str, image_b64: str | None = None) -> dict:
    # Step 1: Extract ingredients
    extracted = _extract_ingredients(raw_input, image_b64)
    meal_name = extracted.get("meal_name", "Meal")
    ingredients = extracted.get("ingredients", [])

    # Step 2: Parallel macro lookup for all ingredients
    lookup_tasks = [lookup_ingredient(ing["name"], ing["weight_g"]) for ing in ingredients]
    lookup_results = await asyncio.gather(*lookup_tasks)

    # Step 3 + 4: Process results, apply LLM fallback where needed, accumulate totals
    totals = {"kcal": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fibre_g": 0.0}
    worst_source = "usda"
    worst_confidence = "high"

    fallback_tasks = []
    fallback_indices = []
    api_macros = []

    for i, (macros, source) in enumerate(lookup_results):
        if macros is None:
            fallback_tasks.append(_llm_fallback_macro(ingredients[i]["name"]))
            fallback_indices.append(i)
            api_macros.append(None)
        else:
            api_macros.append((macros, source, "high"))

    if fallback_tasks:
        fallback_results = await asyncio.gather(*fallback_tasks)
        for idx, (fb_data, confidence) in zip(fallback_indices, fallback_results):
            weight_g = ingredients[idx]["weight_g"]
            factor = weight_g / 100
            macros = {
                "kcal": fb_data.get("kcal", 0) * factor,
                "protein_g": fb_data.get("protein_g", 0) * factor,
                "carbs_g": fb_data.get("carbs_g", 0) * factor,
                "fat_g": fb_data.get("fat_g", 0) * factor,
                "fibre_g": fb_data.get("fibre_g", 0) * factor,
            }
            api_macros[idx] = (macros, "llm_estimate", confidence)

    for macros, source, confidence in api_macros:
        for key in totals:
            totals[key] += macros.get(key, 0)
        if _SOURCE_PRIORITY.get(source, 2) < _SOURCE_PRIORITY.get(worst_source, 2):
            worst_source = source
        if confidence == "low" or (confidence == "medium" and worst_confidence == "high"):
            worst_confidence = confidence

    return {
        "meal_name": meal_name,
        "raw_input": raw_input or "",
        "source": worst_source,
        "confidence": worst_confidence,
        **totals,
    }
