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

# التوكن سيُقرأ من Render (Environment Variables)
BOT_TOKEN = os.environ.get("BOT_TOKEN")

# رابط الـ API الخاص بك
BACKEND_URL = "https://vexvid.onrender.com"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎬 **مرحباً بك في VexVid Bot!**\n\n"
        "أرسل لي رابط فيديو من تيك توك، تويتر، فيسبوك، أو إنستغرام\n"
        "وسأقوم بتحضير الجودات المتاحة لك! 🚀",
        parse_mode="Markdown"
    )

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    if not url.startswith("http"):
        await update.message.reply_text("❌ عذراً، هذا لا يبدو كرابط صحيح.")
        return

    msg = await update.message.reply_text("🔍 جاري تحليل الفيديو...")
    
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(f"{BACKEND_URL}/api/analyze", json={"url": url})
        
        if response.status_code != 200:
            await msg.edit_text(f"❌ خطأ {response.status_code}:\n{response.text}")
            return
        
        data = response.json()
        context.user_data["url"] = url
        
        keyboard = []
        for q in data.get("available_qualities", []):
            size_mb = round(q['size_bytes'] / (1024*1024), 1) if q.get('size_bytes') else "?"
            btn_text = f"🎬 فيديو {q['label']} (~{size_mb}MB)"
            callback_data = f"dl_v_{q['value']}_{q['source_height']}"
            keyboard.append([InlineKeyboardButton(btn_text, callback_data=callback_data)])
        
        keyboard.append([InlineKeyboardButton("🎵 صوت فقط (MP3)", callback_data="dl_a_0_0")])
        
        title = data.get("title", "الفيديو")[:50]
        await msg.edit_text(
            f"📹 **{title}**\n\nاختر الجودة:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    except Exception as e:
        logging.error(f"Error: {e}")
        await msg.edit_text("❌ حدث خطأ في الاتصال بالخادم.")

async def handle_quality(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    data_parts = query.data.split("_")
    is_audio = data_parts[1] == "a"
    quality = data_parts[2]
    source_height = int(data_parts[3])
    
    url = context.user_data.get("url")
    if not url:
        await query.edit_message_text("❌ انتهت الجلسة. أرسل الرابط مجدداً.")
        return
    
    await query.edit_message_text("⏳ جاري تجهيز الملف...")
    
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
            await query.edit_message_text("❌ فشل بدء التحميل.")
            return
        
        job_id = resp.json()["job_id"]
        await monitor_job(query, job_id, is_audio)
    except Exception as e:
        await query.edit_message_text("❌ حدث خطأ أثناء بدء التحميل.")

async def monitor_job(query, job_id, is_audio):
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
                
                # زر التحميل كخطة بديلة
                keyboard = [[InlineKeyboardButton("⬇️ تحميل الملف", url=link)]]

                # إذا كان الحجم أقل من 49 ميجا، نحمل الملف ونرسله
                if size_mb <= 49:
                    await query.edit_message_text("✅ جاري إرسال الملف...")
                    try:
                        async with httpx.AsyncClient() as client:
                            file_resp = await client.get(link, follow_redirects=True)
                            file_bytes = file_resp.content
                            
                            if is_audio:
                                # إرسال الملف كصوت
                                await query.message.reply_audio(
                                    audio=io.BytesIO(file_bytes),
                                    filename="audio.mp3",
                                    caption="🎵 تفضل ملف الصوت الخاص بك."
                                )
                            else:
                                # إرسال الملف كفيديو (مستند)
                                await query.message.reply_document(
                                    document=io.BytesIO(file_bytes), 
                                    filename="video.mp4",
                                    caption="🎬 تفضل الفيديو الخاص بك."
                                )
                        await query.message.delete()
                    except Exception as e:
                        logging.error(f"Telegram upload failed: {e}")
                        await query.edit_message_text(
                            f"✅ **جاهز!**\n📦 الحجم: {size_mb}MB\n\n"
                            f"لم يتمكن تلغرام من إرسال الملف مباشرة.\n"
                            f"اضغط على الزر للتحميل:",
                            reply_markup=InlineKeyboardMarkup(keyboard),
                            parse_mode="Markdown"
                        )
                
                # إذا كان أكبر من 49 ميجا، نرسل زر التحميل مباشرة
                else:
                    await query.edit_message_text(
                        f"✅ **جاهز!**\n\n"
                        f"📦 الحجم: {size_mb}MB (أكبر من 50MB)\n"
                        f"اضغط على الزر أدناه للتحميل:",
                        reply_markup=InlineKeyboardMarkup(keyboard),
                        parse_mode="Markdown"
                    )
                return
            elif status == "failed":
                await query.edit_message_text("❌ فشل التحميل. جرب جودة أخرى.")
                return
        except Exception:
            continue
    await query.edit_message_text("⏱️ انتهت المهلة.")

# خدعة Render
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
    application.add_handler(CallbackQueryHandler(handle_quality))
    
    # تشغيل السيرفر الوهمي في الخلفية
    threading.Thread(target=run_dummy_server, daemon=True).start()
    
    print("Bot is starting...")
    application.run_polling()

if __name__ == "__main__":
    main()
