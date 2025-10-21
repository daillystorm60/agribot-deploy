# bot.py — Conversational AI Assistant for AgriRespect
import os
import json
import difflib
import unicodedata
from pathlib import Path
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from openai import OpenAI
import gspread
from googleapiclient.discovery import build
from google.oauth2.service_account import Credentials

# -------- CONFIG ----------
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
FOLDER_ID = os.getenv("SHEETS_FOLDER_ID")

if not TELEGRAM_TOKEN or not OPENAI_API_KEY or not FOLDER_ID:
    raise SystemExit("❌ Missing TELEGRAM_TOKEN, OPENAI_API_KEY, or SHEETS_FOLDER_ID in .env")

client = OpenAI(api_key=OPENAI_API_KEY)

SCOPES = ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/spreadsheets.readonly"]
creds = Credentials.from_service_account_file("credentials.json", scopes=SCOPES)
drive_service = build("drive", "v3", credentials=creds)
gc = gspread.authorize(creds)

# -------- HELPERS ----------
def normalize_text(s: str) -> str:
    if not s: return ""
    s = str(s).lower().strip()
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))

def get_latest_stock_sheet(folder_id):
    q = f"'{folder_id}' in parents and mimeType='application/vnd.google-apps.spreadsheet'"
    res = drive_service.files().list(q=q, orderBy="createdTime desc", pageSize=5, fields="files(id,name)").execute()
    files = res.get("files", [])
    if not files:
        return None, None
    return files[0]["id"], files[0]["name"]

def read_sheet_records(file_id):
    sh = gc.open_by_key(file_id)
    worksheets = sh.worksheets()
    # pick first sheet with "stock" in name, else first sheet
    chosen = None
    for ws in worksheets:
        if "stock" in normalize_text(ws.title):
            chosen = ws
            break
    if not chosen:
        chosen = worksheets[0]
    records = chosen.get_all_records()
    headers = list(records[0].keys()) if records else chosen.row_values(1)
    return headers, records, chosen.title

def fuzzy_match_product(query, product_names, threshold=0.6):
    query_norm = normalize_text(query)
    best = None
    best_score = 0.0
    for p in product_names:
        ratio = difflib.SequenceMatcher(None, query_norm, normalize_text(p)).ratio()
        if ratio > best_score:
            best = p
            best_score = ratio
    return (best, best_score) if best_score >= threshold else (None, 0)

# -------- AI Conversation ----------
async def ask_openai(messages):
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        max_tokens=300,
        temperature=0.4
    )
    return resp.choices[0].message.content.strip()

# -------- TELEGRAM HANDLERS ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["chat_history"] = []
    await update.message.reply_text("👋 Hello! I’m your AgriRespect AI Assistant. Ask me about stock, prices, or products.")

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_message = (update.message.text or "").strip()
    if not user_message:
        return

    # Step 1: Load latest sheet
    file_id, file_name = get_latest_stock_sheet(FOLDER_ID)
    if not file_id:
        await update.message.reply_text("⚠️ No stock sheets found in Drive.")
        return
    headers, records, sheet_name = read_sheet_records(file_id)

    # Step 2: Prepare product names for matching
    product_col = "Article" if "Article" in headers else headers[0]
    product_names = [str(r.get(product_col, "")).strip() for r in records if r.get(product_col)]

    # Step 3: Fuzzy match product
    best_product, score = fuzzy_match_product(user_message, product_names)

    # Step 4: If product found → build facts
    facts = {}
    if best_product:
        rec = next((r for r in records if str(r.get(product_col, "")).strip() == best_product), None)
        if rec:
            facts = rec

    # Step 5: Build conversation history
    chat_history = context.user_data.get("chat_history", [])
    chat_history.append({"role": "user", "content": user_message})

    # Step 6: Build system + assistant messages
    system_prompt = (
        "You are AgriRespect AI Assistant. "
        "You help clients with agricultural stock and prices. "
        "Always use the factual data provided (never invent numbers). "
        "Reply in the same language as the user. "
        "Be conversational, concise, and professional."
    )

    data_context = f"📊 Latest sheet: {file_name} / {sheet_name}\n"
    if facts:
        data_context += "Here are the facts about the product:\n" + json.dumps(facts, ensure_ascii=False, indent=2)
    else:
        data_context += "No exact product found. Available products include: " + ", ".join(product_names[:10])

    messages = [{"role": "system", "content": system_prompt}]
    for msg in chat_history[-6:]:  # keep last 6 messages
        messages.append(msg)
    messages.append({"role": "system", "content": data_context})

    # Step 7: Ask OpenAI
    ai_reply = await ask_openai(messages)

    # Step 8: Save conversation and reply
    chat_history.append({"role": "assistant", "content": ai_reply})
    context.user_data["chat_history"] = chat_history

    await update.message.reply_text(ai_reply)

# -------- RUN ----------
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    app.run_polling()

if __name__ == "__main__":
    main()
