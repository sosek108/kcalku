EXTRACT_INGREDIENTS = """\
You are a nutrition assistant. Extract all ingredients from the meal description or photo.
Translate everything to English. Estimate the weight in grams for each ingredient based on
typical portion sizes if not specified.

Return ONLY valid JSON, no explanation, no markdown:
{
  "meal_name": "short English meal name",
  "ingredients": [
    {"name": "chicken breast", "weight_g": 200},
    {"name": "brown rice", "weight_g": 150}
  ]
}"""

LLM_FALLBACK_MACRO = """\
Estimate the macronutrients per 100g for: {ingredient_name}
This may be a restaurant dish, regional meal, or homemade recipe.
Return ONLY valid JSON, no explanation:
{{"kcal": 0, "protein_g": 0, "carbs_g": 0, "fat_g": 0, "fibre_g": 0, "confidence": "medium"}}

Use "high" confidence for common dishes you know well, "medium" for estimates,
"low" for highly uncertain guesses."""

EXTRACT_INGREDIENTS_STRICT = """\
You are a nutrition assistant. Return ONLY valid JSON with no extra text, no markdown, \
no code fences. The JSON must have keys "meal_name" (string) and "ingredients" \
(array of objects with "name" and "weight_g"). Nothing else."""
