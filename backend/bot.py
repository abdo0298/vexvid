import os
import asyncio
import logging
import threading
import io
import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
import httpx
import re

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

BOT_TOKEN = os.environ.get("BOT_TOKEN")
BACKEND_URL = "https://vexvid.onrender.com"
WELCOME_BANNER_URL = "https://i.ibb.co/q39jb2h1/file-00000000dcfc82108b858ee4a09b6980.png"
WEBSITE_URL = "https://vexvid.pages.dev/?utm_source=chatgpt.com"

# ⚠️ ضع الرابط الذي نسخته هنا
GOOGLE_SHEET_URL = "https://script.google.com/macros/s/AKfycbzJu2VIbilST-FnMC7ShRhJNmQCIC23eNMjdCp1Bx1GZC4EX4ff4AegnPe95KDOnGun/exec"

# ⚠️ ضع رقمك (ID) هنا لكي يعمل أمر /stats
ADMIN_ID = 5464176148 

TEXTS = {
    "ar": {
        "welcome": "👋 **أهلاً بك في VexVid!**\n\nأنا بوتك السريع لتحميل الفيديوهات بدون علامة مائية من:\n🎵 تيك توك | 📘 فيسبوك | 📸 إنستغرام | 🐦 تويتر | 📌 بينترست\n\n**⚙️ ما الذي أستطيع فعله؟**\nتحميل الفيديو بالجودة التي تريدها، أو تنزيل الصوت فقط (MP3).\n\n⚠️ **ملاحظة هامة:**\nالحد الأقصى لحجم الفيديو هو **200 ميجابايت**.\nإذا كان الفيديو أكبر من 50 ميجابايت، سأرسل لك رابطاً مباشراً.\n\n🚀 **أرسل لي رابط الفيديو الآن للبدء!**",
        "start_prompt": "📥 **أرسل لي رابط الفيديو الذي ترغب في تنزيله الآن.**",
        "lang_changed": "✅ **تم تغيير اللغة إلى العربية بنجاح.**\nأرسل رابط الفيديو للبدء.",
        "analyzing": "🔍 جاري تحليل الفيديو...",
        "choose_quality": "اختر الجودة التي تريدها:",
        "processing": "⏳ جاري تجهيز الملف...",
        "sending": "✅ جاري إرسال الملف...",
        "here_is_video": "🎬 تفضل الفيديو الخاص بك.",
        "here_is_audio": "🎵 تفضل ملف الصوت الخاص بك.",
        "ready": "✅ **جاهز!**\n📦 الحجم: {} ميجا\n\nاضغط على الرابط للتحميل:\n{}",
        "error_url": "❌ عذراً، أرسل رابط فيديو صحيح يبدأ بـ http.",
        "error_size": "❌ عذراً، حجم الفيديو يتجاوز 200 ميجابايت.",
        "error_generic": "❌ حدث خطأ. تأكد من الرابط أو حاول لاحقاً.",
        "error_tiktok_short": "❌ عذراً، هذا الرابط المختصر محمي من تيك توك.\n\n💡 **كيف تحصل على الرابط الصحيح؟**\nافتح الفيديو في تطبيق تيك توك، واضغط على (مشاركة) ثم (نسخ الرابط)، وأرسل الرابط الطويل الذي يبدأ بـ `www.tiktok.com/@...`",
        "video_btn": "🎬 فيديو {} (~{}MB)",
        "audio_btn": "🎵 صوت فقط (MP3)",
        "website_msg": "🌐 **زيارة الموقع**\n\nاضغط على الزر أدناه للانتقال إلى موقعنا الرسمي وتجربة مميزة:",
        "visit_btn": "🌐 زيارة VexVid",
        "choose_lang": "👋 Choose your language | اختر لغتك"
    },
    "en": {
        "welcome": "👋 **Welcome to VexVid!**\n\nI am your fast bot to download videos without watermarks from:\n🎵 TikTok | 📘 Facebook | 📸 Instagram | 🐦 Twitter | 📌 Pinterest\n\n**⚙️ What can I do?**\nDownload videos in your preferred quality, or extract audio (MP3).\n\n⚠️ **Important Note:**\nMaximum video size is **200 MB**.\nIf the video is larger than 50 MB, I will send you a direct link.\n\n🚀 **Send me the video link now to start!**",
        "start_prompt": "📥 **Send me the video link you want to download now.**",
        "lang_changed": "✅ **Language changed to English successfully.**\nSend a video link to start.",
        "analyzing": "🔍 Analyzing video...",
        "choose_quality": "Choose the quality you want:",
        "processing": "⏳ Preparing file...",
        "sending": "✅ Sending file...",
        "here_is_video": "🎬 Here is your video.",
        "here_is_audio": "🎵 Here is your audio file.",
        "ready": "✅ **Ready!**\n📦 Size: {}MB\n\nClick the link to download:\n{}",
        "error_url": "❌ Sorry, please send a valid video link starting with http.",
        "error_size": "❌ Sorry, the video exceeds 200 MB.",
        "error_generic": "❌ An error occurred. Check the link or try again later.",
        "error_tiktok_short": "❌ Sorry, this short link is protected by TikTok.\n\n💡 **How to get the correct link?**\nOpen the video in the TikTok app, click (Share) then (Copy link), and send the long link starting with `www.tiktok.com/@...`",
        "video_btn": "🎬 Video {} (~{}MB)",
        "audio_btn": "🎵 Audio only (MP3)",
        "website_msg": "🌐 **Visit Website**\n\nClick the button below to visit our official website:",
        "visit_btn": "🌐 Visit VexVid",
        "choose_lang": "👋 Choose your language | اختر لغتك"
    }
}

def get_text(context, key, *args):
    lang = context.user_data.get("lang", "ar")
    text = TEXTS[lang].get(key, TEXTS[lang].get(key, ""))
    if args:
        return text.format(*args)
    return text

def get_web_btn(context):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(get_text(context, "visit_btn"), url=WEBSITE_URL)]
    ])

def get_lang_btn():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")],
        [InlineKeyboardButton("🇸🇦 العربية", callback_data="lang_ar")]
    ])

async def delete_last_bot_msg(update, context):
    msg_id = context.user_data.get("last_bot_msg_id")
    if msg_id:
        try:
            await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=msg_id)
        except Exception:
            pass
    context.user_data["last_bot_msg_id"] = None

# دالة لتسجيل الأحداث في Google Sheets
async def log_event(user_id, action, details=""):
    try:
        async with httpx.AsyncClient() as client:
            await client.post(
                GOOGLE_SHEET_URL,
                json={"user_id": user_id, "action": action, "details": details},
                timeout=10
            )
    except Exception as e:
        logging.error(f"Failed to log to Google Sheets: {e}")

# دالة الإحصائيات (تظهر لك فقط)
async def get_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ هذا الأمر مخصص للمطور فقط.")
        return
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                GOOGLE_SHEET_URL,
                json={"action": "get_stats"},
                timeout=10
            )
            data = response.json()
            
            await update.message.reply_text(
                f"📊 **إحصائيات VexVid اليوم:**\n\n"
                f"👥 مستخدمون جدد: {data.get('users', 0)}\n"
                f"📥 طلبات تحميل: {data.get('downloads', 0)}\n\n"
                f"📈 **الإجمالي الكلي:** {data.get('total', 0)} حدث مسجل."
            )
    except Exception as e:
        await update.message.reply_text(f"❌ حدث خطأ أثناء جلب الإحصائيات: {e}")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    # تسجيل المستخدم الجديد وإرسال إشعار
    if "has_started" not in context.user_data:
        context.user_data["has_started"] = True
        await log_event(user_id, "new_user", update.effective_user.username or "No Username")
        
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"🔔 **مستخدم جديد دخل البوت!**\nالاسم: {update.effective_user.first_name}\nالمعرف: {user_id}"
            )
        except Exception:
            pass

    await delete_last_bot_msg(update, context)

    if "lang" not in context.user_data:
        msg = await update.message.reply_photo(
            photo=WELCOME_BANNER_URL,
            caption=get_text(context, "choose_lang"),
            reply_markup=get_lang_btn()
        )
        context.user_data["last_bot_msg_id"] = msg.message_id
        return

    msg = await update.message.reply_text(
        get_text(context, "start_prompt"),
        parse_mode="Markdown"
    )
    context.user_data["last_bot_msg_id"] = msg.message_id

async def lang_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await delete_last_bot_msg(update, context)
    msg = await update.message.reply_text(
        "👋 Choose your language | اختر لغتك",
        reply_markup=get_lang_btn()
    )
    context.user_data["last_bot_msg_id"] = msg.message_id

async def web_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await delete_last_bot_msg(update, context)
    await update.message.reply_text(
        get_text(context, "website_msg"),
        reply_markup=get_web_btn(context),
        parse_mode="Markdown"
    )

async def set_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    lang = query.data.split("_")[1]
    context.user_data["lang"] = lang
    
    try:
        await query.message.delete()
    except Exception:
        pass

    if "has_seen_welcome" not in context.user_data:
        context.user_data["has_seen_welcome"] = True
        msg = await query.message.reply_photo(
            photo=WELCOME_BANNER_URL,
            caption=TEXTS[lang]["welcome"],
            parse_mode="Markdown"
        )
    else:
        msg = await query.message.reply_text(
            get_text(context, "lang_changed"),
            parse_mode="Markdown"
        )
    
    context.user_data["last_bot_msg_id"] = msg.message_id

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await delete_last_bot_msg(update, context)
    await asyncio.sleep(0.5)

    original_url = update.message.text.strip()
    if not original_url.startswith("http"):
        await update.message.reply_text(get_text(context, "error_url"))
        return

    # تسجيل الطلب
    await log_event(user_id, "download_request", original_url[:50])

    url = original_url
    if "tiktok.com" in url:
        match = re.search(r'/v/(\d+)', url)
        if match:
            video_id = match.group(1)
            url = f"https://www.tiktok.com/@user/video/{video_id}"
            logging.info(f"Bot cleaned TikTok URL to: {url}")

    msg = await update.message.reply_text(get_text(context, "analyzing"))
    
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(f"{BACKEND_URL}/api/analyze", json={"url": url})
        
        if response.status_code != 200:
            if "vt.tiktok.com" in original_url or "vm.tiktok.com" in original_url or "/t/" in original_url:
                await msg.edit_text(get_text(context, "error_tiktok_short"), parse_mode="Markdown")
            else:
                await msg.edit_text(get_text(context, "error_generic"))
            return
        
        data = response.json()
        
        original_size = data.get("filesize") or data.get("filesize_approx") or 0
        if original_size > 200 * 1024 * 1024:
            await msg.edit_text(get_text(context, "error_size"))
            return

        context.user_data["url"] = url
        
        keyboard = []
        for q in data.get("available_qualities", []):
            size_mb = round(q['size_bytes'] / (1024*1024), 1) if q.get('size_bytes') else "?"
            btn_text = get_text(context, "video_btn", q['label'], size_mb)
            callback_data = f"dl_v_{q['value']}_{q['source_height']}"
            keyboard.append([InlineKeyboardButton(btn_text, callback_data=callback_data)])
        
        keyboard.append([InlineKeyboardButton(get_text(context, "audio_btn"), callback_data="dl_a_0_0")])
        
        title = data.get("title", "الفيديو")[:50]
        await msg.edit_text(
            f"📹 **{title}**\n\n{get_text(context, 'choose_quality')}",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    except Exception as e:
        logging.error(f"Error: {e}")
        await msg.edit_text(get_text(context, "error_generic"))

async def handle_quality(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if "lang" not in context.user_data:
        context.user_data["lang"] = "ar"

    data_parts = query.data.split("_")
    is_audio = data_parts[1] == "a"
    quality = data_parts[2]
    source_height = int(data_parts[3])
    
    url = context.user_data.get("url")
    if not url:
        await query.edit_message_text(get_text(context, "error_generic"))
        return
    
    await query.edit_message_text(get_text(context, "processing"))
    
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
            await query.edit_message_text(get_text(context, "error_generic"))
            return
        
        job_id = resp.json()["job_id"]
        await monitor_job(query, job_id, is_audio, context)
    except Exception as e:
        await query.edit_message_text(get_text(context, "error_generic"))

async def monitor_job(query, job_id, is_audio, context):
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

                if size_mb <= 49:
                    await query.edit_message_text(get_text(context, "sending"))
                    try:
                        async with httpx.AsyncClient() as client:
                            file_resp = await client.get(link, follow_redirects=True)
                            file_bytes = file_resp.content
                            
                            if is_audio:
                                await query.message.reply_audio(
                                    audio=io.BytesIO(file_bytes),
                                    filename="audio.mp3",
                                    caption=get_text(context, "here_is_audio"),
                                    reply_markup=get_web_btn(context)
                                )
                            else:
                                await query.message.reply_video(
                                    video=io.BytesIO(file_bytes), 
                                    caption=get_text(context, "here_is_video"),
                                    reply_markup=get_web_btn(context)
                                )
                        await query.message.delete()
                    except Exception as e:
                        logging.error(f"Telegram upload failed: {e}")
                        await query.edit_message_text(
                            get_text(context, "ready", size_mb, link),
                            reply_markup=get_web_btn(context),
                            disable_web_page_preview=True
                        )
                else:
                    await query.edit_message_text(
                        get_text(context, "ready", size_mb, link),
                        reply_markup=get_web_btn(context),
                        disable_web_page_preview=True
                    )
                return
            elif status == "failed":
                await query.edit_message_text(get_text(context, "error_generic"))
                return
        except Exception:
            continue
    await query.edit_message_text(get_text(context, "error_generic"))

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
    application.add_handler(CommandHandler("lang", lang_command))
    application.add_handler(CommandHandler("web", web_command))
    application.add_handler(CommandHandler("stats", get_stats)) # أمر الإحصائيات
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))
    application.add_handler(CallbackQueryHandler(set_language, pattern="^lang_|^change_lang$"))
    application.add_handler(CallbackQueryHandler(handle_quality))
    
    threading.Thread(target=run_dummy_server, daemon=True).start()
    
    print("Bot is starting...")
    application.run_polling()

if __name__ == "__main__":
    main()
