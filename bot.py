#!/usr/bin/env python3
"""
Nexus Panel Telegram Bot
- Upload large databases
- Select section
- Auto register in panel
"""

import os
import logging
from pathlib import Path
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters, ConversationHandler
)
from sqlalchemy import create_engine, Column, Integer, String, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker

# ---------------- Config ----------------
BOT_TOKEN = "9153636591:AAGWsCjX_nt72b4KMKEuKCLkqLpeUhDKU3U"
BASE_DIR = Path(__file__).parent
DATABASES_DIR = BASE_DIR / "databases"
DATABASES_DIR.mkdir(exist_ok=True)

# Panel DB
engine = create_engine(f"sqlite:///{BASE_DIR / 'panel.db'}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

class Section(Base):
    __tablename__ = "sections"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    short_name = Column(String, unique=True)

class Database(Base):
    __tablename__ = "databases"
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey("sections.id"))
    name = Column(String)
    filename = Column(String)
    file_type = Column(String)
    size_mb = Column(String)
    is_active = Column(Boolean, default=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow)

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

# Conversation states
WAITING_FILE, WAITING_SECTION = range(2)

# ---------------- Handlers ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔥 *Nexus Panel Bot*\n\n"
        "Badi database files yahan upload karo.\n\n"
        "Commands:\n"
        "/upload - File upload + section select\n"
        "/sections - Available sections dikhao\n"
        "/cancel - Cancel current upload",
        parse_mode="Markdown"
    )

async def sections_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db = SessionLocal()
    sections = db.query(Section).all()
    db.close()
    if not sections:
        await update.message.reply_text("Koi section nahi bana abhi. Pehle panel se section banao.")
        return
    text = "📂 *Sections:*\n\n"
    for s in sections:
        text += f"• {s.name} (`{s.short_name}`)\n"
    await update.message.reply_text(text, parse_mode="Markdown")

async def upload_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📁 Ab database file bhejo (SQLite / CSV / JSON / any)")
    return WAITING_FILE

async def receive_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.document:
        await update.message.reply_text("File bhejo (document ke roop mein).")
        return WAITING_FILE

    doc = update.message.document
    context.user_data["file_id"] = doc.file_id
    context.user_data["filename"] = doc.file_name or "uploaded.db"
    context.user_data["file_size"] = doc.file_size or 0

    # show sections
    db = SessionLocal()
    sections = db.query(Section).all()
    db.close()

    if not sections:
        await update.message.reply_text("Pehle panel se section banao (Instagram, Telegram etc.)")
        return ConversationHandler.END

    keyboard = []
    for s in sections:
        keyboard.append([InlineKeyboardButton(f"{s.name} ({s.short_name})", callback_data=f"sec_{s.short_name}")])

    await update.message.reply_text(
        f"File mili: `{context.user_data['filename']}`\n\nAb section select karo:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )
    return WAITING_SECTION

async def section_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    short_name = query.data.replace("sec_", "")
    filename = context.user_data.get("filename", "file.db")
    file_id = context.user_data.get("file_id")

    if not file_id:
        await query.edit_message_text("Error: file missing. /upload se dubara try karo.")
        return ConversationHandler.END

    # download file
    await query.edit_message_text("⬇️ Downloading file...")

    file = await context.bot.get_file(file_id)
    save_dir = DATABASES_DIR / short_name
    save_dir.mkdir(exist_ok=True)
    save_path = save_dir / filename

    await file.download_to_drive(str(save_path))

    size_mb = round(save_path.stat().st_size / (1024 * 1024), 2)
    ext = filename.split(".")[-1].lower()
    file_type_map = {
        "db": "sqlite", "sqlite": "sqlite", "sqlite3": "sqlite",
        "csv": "csv", "json": "json", "xlsx": "xlsx"
    }
    file_type = file_type_map.get(ext, "unknown")

    # register in panel DB
    db = SessionLocal()
    section = db.query(Section).filter(Section.short_name == short_name).first()
    if section:
        db_entry = Database(
            section_id=section.id,
            name=filename.rsplit(".", 1)[0],
            filename=filename,
            file_type=file_type,
            size_mb=str(size_mb),
            is_active=True
        )
        db.add(db_entry)
        db.commit()
    db.close()

    await query.edit_message_text(
        f"✅ *Done!*\n\n"
        f"Section: `{short_name}`\n"
        f"File: `{filename}`\n"
        f"Size: {size_mb} MB\n\n"
        f"API ready:\n"
        f"`/api/{short_name}?key=YOUR_KEY&username=...`",
        parse_mode="Markdown"
    )
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END

def main():
    import asyncio
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("upload", upload_start)],
        states={
            WAITING_FILE: [MessageHandler(filters.Document.ALL, receive_file)],
            WAITING_SECTION: [CallbackQueryHandler(section_selected, pattern="^sec_")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        per_message=False,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("sections", sections_cmd))
    app.add_handler(conv)
    app.add_handler(CommandHandler("cancel", cancel))

    print("Bot starting...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
