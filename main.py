import asyncio
import base64
import os
from datetime import date

import psycopg2
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

import db
from pipeline import process_meal

load_dotenv()

TARGET_KCAL = float(os.environ.get("TARGET_KCAL", 2400))
TARGET_PROTEIN_G = float(os.environ.get("TARGET_PROTEIN_G", 150))
TARGET_CARBS_G = float(os.environ.get("TARGET_CARBS_G", 280))
TARGET_FAT_G = float(os.environ.get("TARGET_FAT_G", 80))

_DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _meal_summary(result: dict) -> str:
    return (
        f"Logged: {result['meal_name']}\n"
        f"  Calories  {result['kcal']:.0f} kcal\n"
        f"  Protein   {result['protein_g']:.0f} g\n"
        f"  Carbs     {result['carbs_g']:.0f} g\n"
        f"  Fat       {result['fat_g']:.0f} g\n"
        f"  Fibre     {result['fibre_g']:.0f} g\n"
        f"Source: {result['source']}"
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text
    try:
        result = await process_meal(text)
        db.insert_meal(
            result["meal_name"], result["raw_input"],
            result["kcal"], result["protein_g"], result["carbs_g"],
            result["fat_g"], result["fibre_g"],
            result["source"], result["confidence"],
        )
        await update.message.reply_text(_meal_summary(result))
    except psycopg2.Error:
        await update.message.reply_text("Could not save meal — database unavailable. Try again.")
    except Exception as e:
        await update.message.reply_text(f"Something went wrong: {e}")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        photo_bytes = await file.download_as_bytearray()
        image_b64 = base64.b64encode(photo_bytes).decode()
        caption = update.message.caption or ""

        result = await process_meal(caption, image_b64)
        db.insert_meal(
            result["meal_name"], result["raw_input"] or "(photo)",
            result["kcal"], result["protein_g"], result["carbs_g"],
            result["fat_g"], result["fibre_g"],
            result["source"], result["confidence"],
        )
        await update.message.reply_text(_meal_summary(result))
    except psycopg2.Error:
        await update.message.reply_text("Could not save meal — database unavailable. Try again.")
    except Exception as e:
        await update.message.reply_text(f"Something went wrong: {e}")


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        t = db.get_today_totals()
        count = t["meal_count"]
        lines = [f"Today — {count} meal{'s' if count != 1 else ''} logged\n"]

        def row(label, val, target):
            remaining = target - val
            return f"  {label:<10} {val:>7,.0f} / {target:,.0f}{'':>3}({remaining:+,.0f} remaining)"

        lines.append(row("Calories", t["kcal"], TARGET_KCAL) + " kcal")
        lines.append(row("Protein", t["protein_g"], TARGET_PROTEIN_G) + " g")
        lines.append(row("Carbs", t["carbs_g"], TARGET_CARBS_G) + " g")
        lines.append(row("Fat", t["fat_g"], TARGET_FAT_G) + " g")

        # Warnings when within 10% of target
        warnings = []
        for label, val, target in [
            ("Calories", t["kcal"], TARGET_KCAL),
            ("Protein", t["protein_g"], TARGET_PROTEIN_G),
            ("Carbs", t["carbs_g"], TARGET_CARBS_G),
            ("Fat", t["fat_g"], TARGET_FAT_G),
        ]:
            if val >= target * 0.9:
                warnings.append(f"! {label} is close to your daily limit.")

        if warnings:
            lines.append("")
            lines.extend(warnings)

        await update.message.reply_text("\n".join(lines))
    except Exception as e:
        await update.message.reply_text(f"Could not fetch today's data: {e}")


async def cmd_week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        rows = db.get_week_rows()
        if not rows:
            await update.message.reply_text("No meals logged in the last 7 days.")
            return

        lines = ["Last 7 days"]
        for row in rows:
            day_label = _DAY_ABBR[row["day"].weekday()]
            lines.append(
                f"  {day_label}  {row['kcal']:>6,.0f} kcal  "
                f"P {row['protein_g']:.0f}g  "
                f"C {row['carbs_g']:.0f}g  "
                f"F {row['fat_g']:.0f}g"
            )
        await update.message.reply_text("\n".join(lines))
    except Exception as e:
        await update.message.reply_text(f"Could not fetch weekly data: {e}")


def main():
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    app = Application.builder().token(token).build()

    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("week", cmd_week))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("Kcalku bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
