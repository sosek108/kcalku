import os
import asyncio
import httpx
from dotenv import load_dotenv

load_dotenv()

_USDA_KEY = os.environ.get("USDA_API_KEY", "")
_USDA_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
_OFF_URL = "https://world.openfoodfacts.org/cgi/search.pl"


async def fetch_usda(ingredient_name: str, weight_g: float) -> dict | None:
    params = {
        "query": ingredient_name,
        "api_key": _USDA_KEY,
        "dataType": "Foundation,SR Legacy",
        "pageSize": 1,
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(_USDA_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    foods = data.get("foods", [])
    if not foods:
        return None

    nutrients = {n["nutrientName"]: n.get("value", 0) for n in foods[0].get("foodNutrients", [])}

    kcal_per_100g = nutrients.get("Energy", 0)
    if not kcal_per_100g:
        return None

    factor = weight_g / 100
    return {
        "kcal": kcal_per_100g * factor,
        "protein_g": nutrients.get("Protein", 0) * factor,
        "carbs_g": nutrients.get("Carbohydrate, by difference", 0) * factor,
        "fat_g": nutrients.get("Total lipid (fat)", 0) * factor,
        "fibre_g": nutrients.get("Fiber, total dietary", 0) * factor,
    }


async def fetch_open_food_facts(ingredient_name: str, weight_g: float) -> dict | None:
    params = {
        "search_terms": ingredient_name,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": 1,
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(_OFF_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    products = data.get("products", [])
    if not products:
        return None

    nm = products[0].get("nutriments", {})
    kcal_per_100g = nm.get("energy-kcal_100g", 0)
    if not kcal_per_100g:
        return None

    factor = weight_g / 100
    return {
        "kcal": kcal_per_100g * factor,
        "protein_g": nm.get("proteins_100g", 0) * factor,
        "carbs_g": nm.get("carbohydrates_100g", 0) * factor,
        "fat_g": nm.get("fat_100g", 0) * factor,
        "fibre_g": nm.get("fiber_100g", 0) * factor,
    }


async def lookup_ingredient(name: str, weight_g: float) -> tuple[dict | None, str | None]:
    usda_result, off_result = await asyncio.gather(
        fetch_usda(name, weight_g),
        fetch_open_food_facts(name, weight_g),
    )
    if usda_result is not None:
        return usda_result, "usda"
    if off_result is not None:
        return off_result, "open_food_facts"
    return None, None
