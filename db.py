import os
import sys
import psycopg2
from dotenv import load_dotenv

load_dotenv()

_DSN = os.environ["POSTGRES_DSN"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS meals (
    id           SERIAL PRIMARY KEY,
    logged_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    meal_name    TEXT,
    raw_input    TEXT,
    kcal         NUMERIC(7,2),
    protein_g    NUMERIC(6,2),
    carbs_g      NUMERIC(6,2),
    fat_g        NUMERIC(6,2),
    fibre_g      NUMERIC(6,2),
    source       TEXT,
    confidence   TEXT
);

CREATE INDEX IF NOT EXISTS meals_logged_at_idx ON meals (logged_at);
"""


def get_connection():
    return psycopg2.connect(_DSN)


def insert_meal(meal_name, raw_input, kcal, protein_g, carbs_g, fat_g, fibre_g, source, confidence):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO meals (meal_name, raw_input, kcal, protein_g, carbs_g, fat_g, fibre_g, source, confidence)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (meal_name, raw_input, kcal, protein_g, carbs_g, fat_g, fibre_g, source, confidence),
            )


def get_today_totals() -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    COALESCE(SUM(kcal), 0)       AS kcal,
                    COALESCE(SUM(protein_g), 0)  AS protein_g,
                    COALESCE(SUM(carbs_g), 0)    AS carbs_g,
                    COALESCE(SUM(fat_g), 0)      AS fat_g,
                    COALESCE(SUM(fibre_g), 0)    AS fibre_g,
                    COUNT(*)                     AS meal_count
                FROM meals
                WHERE logged_at::date = CURRENT_DATE
            """)
            row = cur.fetchone()
            return {
                "kcal": float(row[0]),
                "protein_g": float(row[1]),
                "carbs_g": float(row[2]),
                "fat_g": float(row[3]),
                "fibre_g": float(row[4]),
                "meal_count": int(row[5]),
            }


def get_week_rows() -> list:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    logged_at::date              AS day,
                    COALESCE(SUM(kcal), 0)       AS kcal,
                    COALESCE(SUM(protein_g), 0)  AS protein_g,
                    COALESCE(SUM(carbs_g), 0)    AS carbs_g,
                    COALESCE(SUM(fat_g), 0)      AS fat_g
                FROM meals
                WHERE logged_at >= NOW() - INTERVAL '7 days'
                GROUP BY logged_at::date
                ORDER BY logged_at::date DESC
            """)
            rows = cur.fetchall()
            return [
                {
                    "day": row[0],
                    "kcal": float(row[1]),
                    "protein_g": float(row[2]),
                    "carbs_g": float(row[3]),
                    "fat_g": float(row[4]),
                }
                for row in rows
            ]


if __name__ == "__main__":
    if "--migrate" in sys.argv:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA)
        print("Migration complete.")
    else:
        print("Usage: python db.py --migrate")
