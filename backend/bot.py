import os
import asyncio
import logging
import threading
import io
from http.server import BaseHTTPRequestHandler, HTTPServer
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
import httpx

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

BOT_TOKEN = os.environ.get("BOT_TOKEN")
BACKEND_URL = "https://vexvid.onrender.com"

# رابط الصورة
WELCOME_BANNER_URL = "https://i.ibb.co/bRMYZ5XT/file-0000000040888210bb1ab169edcf3abe.png"

# --- القواميس (النصوص) ---
TEXTS = {
    "ar": {
        "welcome": (
            "👋 **أهلاً بك في SaveFast!**\n\n"
            "أنا بوتك السريع لتحميل الفيديوهات بدون علامة مائية من:\n"
            "🎵 تيك توك | 📘 فيسبوك | 📸 إنستغرام | 🐦 تويتر | 📌 بينترست\n\n"
            "**⚙️ ما الذي أستطيع فعله؟**\n"
            "تحميل الفيديو بالجودة التي تريدها، أو تنزيل الصوت فقط (MP3).\n\n"
            "⚠️ **ملاحظة هامة:**\n"
            "الحد الأقصى لحجم الفيديو هو **200 ميجابايت**.\n"
            "إذا كان الفيديو أكبر من 50 ميجابايت، سأرسل لك زر تحميل مباشر.\n\n"
            "🚀 **أرسل لي رابط الفيديو الآن للبدء!**"
        ),
        "choose_lang": "اختر اللغة:",
        "analyzing": "🔍 جاري تحليل الفيديو...",
        "choose_quality": "اختر الجودة التي تريدها:",
        "processing": "⏳ جاري تجهيز الملف...",
        "sending": "✅ جاري إرسال الملف...",
        "here_is_video": "🎬 تفضل الفيديو الخاص بك.",
        "here_is_audio": "🎵 تفضل ملف الصوت الخاص بك.",
        "ready": "✅ **جاهز!**\n📦 الحجم: {}MB\n\nاضغط للتحميل:",
        "error_url": "❌ عذراً، أرسل رابط فيديو صحيح يبدأ بـ http.",
        "error_size": "❌ عذراً، حجم الفيديو يتجاوز 200 ميجابايت.",
        "error_generic": "❌ حدث خطأ. تأكد من الرابط أو حاول لاحقاً.",
        "video_btn": "🎬 فيديو {label} (~{size}MB)",
        "audio_btn": "🎵 صوت فقط (MP3)",
        "back_btn": "🔙 رجوع للجودات",
        "dl_btn": "⬇️ تحميل الملف",
        "start_btn": "🚀 بدء الاستخدام"
    },
    "en": {
        "welcome": (
            "👋 **Welcome to SaveFast!**\n\n"
            "I am your fast bot to download videos without watermarks from:\n"
            "🎵 TikTok | 📘 Facebook | 📸 Instagram | 🐦 Twitter | 📌 Pinterest\n\n"
            "**⚙️ What can I do?**\n"
            "Download videos in your preferred quality, or extract audio (MP3).\n\n"
            "⚠️ **Important Note:**\n"
            "Maximum video size is **200 MB**.\n"
            "If the video is larger than 50 MB, I will send you a direct download button.\n\n"
            "🚀 **Send me the video link now to start!**"
        ),
        "choose_lang": "Choose language:",
        "analyzing": "🔍 Analyzing video...",
        "choose_quality": "Choose the quality you want:",
        "processing": "⏳ Preparing file...",
        "sending": "✅ Sending file...",
        "here_is_video": "🎬 Here is your video.",
        "here_is_audio": "🎵 Here is your audio file.",
        "ready": "✅ **Ready!**\n📦 Size: {}MB\n\nClick to download:",
        "error_url": "❌ Sorry, please send a valid video link starting with http.",
        "error_size": "❌ Sorry, the video exceeds 200 MB.",
        "error_generic": "❌ An error occurred. Check the link or try again later.",
        "video_btn": "🎬 Video {label} (~{size}MB)",
        "audio_btn": "🎵 Audio only (MP3)",
        "back_btn": "🔙 Back to qualities",
        "dl_btn": "⬇️ Download File",
        "start_btn": "🚀 Start Using"
    }
}

def get_text(user_id, context, key, *args):
    # تحديد اللغة الافتراضية (العربية)
    lang = context.user_data.get("lang", "ar")
    text = TEXTS[lang].get(key, TEXTS["ar"].get(key, ""))
    if args:
        return text.format(*args)
    return text

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # إعداد أزرار اختيار اللغة
    keyboard = [
        [InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")],
        [InlineKeyboardButton("🇸🇦 العربية", callback_data="lang_ar")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    # إرسال رسالة الترحيب الأولى مع طلب اختيار اللغة
    msg = await update.message.reply_photo(
        photo=WELCOME_BANNER_URL,
        caption="👋 Choose your language | اختر لغتك",
        reply_markup=reply_markup
    )
    context.user_data["welcome_msg_id"] = msg.message_id

async def set_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    lang = query.data.split("_")[1]
    context.user_data["lang"] = lang
    
    # حذف رسالة اختيار اللغة
    try:
        await query.message.delete()
    except Exception:
        pass

    # إرسال رسالة الترحيب باللغة المختارة
    welcome_text = TEXTS[lang]["welcome"]
    
    await query.message.reply_photo(
        photo=WELCOME_BANNER_URL,
        caption=welcome_text,
        parse_mode="Markdown"
    )

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # حذف رسالة الترحيب القديمة إذا كانت موجودة
    if "welcome_msg_id" in context.user_data:
        try:
            await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=context.user_data["welcome_msg_id"])
            del context.user_data["welcome_msg_id"]
        except Exception:
            pass

    url = update.message.text.strip()
    if not url.startswith("http"):
        await update.message.reply_text(get_text(update.effective_user.id, context, "error_url"))
        return

    msg = await update.message.reply_text(get_text(update.effective_user.id, context, "analyzing"))
    
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(f"{BACKEND_URL}/api/analyze", json={"url": url})
        
        if response.status_code != 200:
            await msg.edit_text(get_text(update.effective_user.id, context, "error_generic"))
            return
        
        data = response.json()
        
        original_size = data.get("filesize") or data.get("filesize_approx") or 0
        if original_size > 200 * 1024 * 1024:
            await msg.edit_text(get_text(update.effective_user.id, context, "error_size"))
            return

        context.user_data["url"] = url
        
        keyboard = []
        for q in data.get("available_qualities", []):
            size_mb = round(q['size_bytes'] / (1024*1024), 1) if q.get('size_bytes') else "?"
            btn_text = get_text(update.effective_user.id, context, "video_btn", q['label'], size_mb)
            callback_data = f"dl_v_{q['value']}_{q['source_height']}"
            keyboard.append([InlineKeyboardButton(btn_text, callback_data=callback_data)])
        
        keyboard.append([InlineKeyboardButton(get_text(update.effective_user.id, context, "audio_btn"), callback_data="dl_a_0_0")])
        
        title = data.get("title", "الفيديو")[:50]
        await msg.edit_text(
            f"📹 **{title}**\n\n{get_text(update.effective_user.id, context, 'choose_quality')}",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    except Exception as e:
        logging.error(f"Error: {e}")
        await msg.edit_text(get_text(update.effective_user.id, context, "error_generic"))

async def handle_quality(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "back":
        url = context.user_data.get("url")
        if not url:
            await query.edit_message_text(get_text(update.effective_user.id, context, "error_generic"))
            return
        msg = await query.edit_message_text(get_text(update.effective_user.id, context, "analyzing"))
        await handle_url(Update(update_id=update.update_id, message=msg), context)
        return

    data_parts = query.data.split("_")
    is_audio = data_parts[1] == "a"
    quality = data_parts[2]
    source_height = int(data_parts[3])
    
    url = context.user_data.get("url")
    if not url:
        await query.edit_message_text(get_text(update.effective_user.id, context, "error_generic"))
        return
    
    await query.edit_message_text(get_text(update.effective_user.id, context, "processing"))
    
    payload = {
        "url": url,
        "quality": quality if not is_audio else "best",
        "source_height": source_height if source_height != 0 else None,
        "audio_only": is_audio
    }
    
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{BACKEND_URL}/api/download", json=payload)
        
        if resp.status_code != 200:
            await query.edit_message_text(get_text(update.effective_user.id, context, "error_generic"))
            return
        
        job_id = resp.json()["job_id"]
        await monitor_job(query, job_id, is_audio, update.effective_user.id, context)
    except Exception as e:
        await query.edit_message_text(get_text(update.effective_user.id, context, "error_generic"))

async def monitor_job(query, job_id, is_audio, user_id, context):
    for _ in range(60):
        await asyncio.sleep(5)
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(f"{BACKEND_URL}/api/download/status/{job_id}")
            
            status_data = resp.json()
            status = status_data.get("status")
            
            if status == "ready":
                size = status_data.get("file_size", 0)
                size_mb = round(size / (1024*1024), 1)
                link = f"{BACKEND_URL}/api/download/file/{job_id}"
                
                keyboard = [
                    [InlineKeyboardButton(get_text(user_id, context, "dl_btn"), url=link)],
                    [InlineKeyboardButton(get_text(user_id, context, "back_btn"), callback_data="back")]
                ]

                if size_mb <= 49:
                    await query.edit_message_text(get_text(user_id, context, "sending"))
                    try:
                        async with httpx.AsyncClient() as client:
                            file_resp = await client.get(link, follow_redirects=True)
                            file_bytes = file_resp.content
                            
                            if is_audio:
                                await query.message.reply_audio(
                                    audio=io.BytesIO(file_bytes),
                                    filename="audio.mp3",
                                    caption=get_text(user_id, context, "here_is_audio")
                                )
                            else:
                                await query.message.reply_document(
                                    document=io.BytesIO(file_bytes), 
                                    filename="video.mp4",
                                    caption=get_text(user_id, context, "here_is_video")
                                )
                        await query.message.delete()
                    except Exception as e:
                        logging.error(f"Telegram upload failed: {e}")
                        await query.edit_message_text(
                            get_text(user_id, context, "ready", size_mb),
                            reply_markup=InlineKeyboardMarkup(keyboard),
                            parse_mode="Markdown"
                        )
                else:
                    await query.edit_message_text(
                        get_text(user_id, context, "ready", size_mb),
                        reply_markup=InlineKeyboardMarkup(keyboard),
                        parse_mode="Markdown"
                    )
                return
            elif status == "failed":
                await query.edit_message_text(get_text(user_id, context, "error_generic"))
                return
        except Exception:
            continue
    await query.edit_message_text(get_text(user_id, context, "error_generic"))

def run_dummy_server():
    class DummyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Bot is running!")
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(('0.0.0.0', port), DummyHandler).serve_forever()

def main():
    if not BOT_TOKEN:
        print("Error: BOT_TOKEN is missing!")
        return
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))
    application.add_handler(CallbackQueryHandler(set_language, pattern="^lang_"))
    application.add_handler(CallbackQueryHandler(handle_quality))
    
    threading.Thread(target=run_dummy_server, daemon=True).start()
    
    print("Bot is starting...")
    application.run_polling()

if __name__ == "__main__":
    main()
