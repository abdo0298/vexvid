import os
import asyncio
import logging
import threading
import io
import datetime
import json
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

ADMIN_ID = 5464176148 

STATS_FILE = "user_stats.json"
DAILY_STATS_FILE = "daily_stats.txt"

def load_stats():
    if os.path.exists(STATS_FILE):
        with open(STATS_FILE, "r") as f:
            return json.load(f)
    return {}

def save_stats(data):
    with open(STATS_FILE, "w") as f:
        json.dump(data, f)

def update_user_stat(user_id, key):
    data = load_stats()
    user_id_str = str(user_id)
    if user_id_str not in data:
        data[user_id_str] = {"success": 0, "failed": 0}
    
    data[user_id_str][key] += 1
    save_stats(data)
    return data[user_id_str]

def load_daily_stats():
    today = datetime.date.today().strftime("%Y-%m-%d")
    if os.path.exists(DAILY_STATS_FILE):
        with open(DAILY_STATS_FILE, "r") as f:
            lines = f.read().splitlines()
            if len(lines) >= 3 and lines[0] == today:
                return int(lines[1]), int(lines[2])
    return 0, 0

def update_daily_stats(is_success):
    today = datetime.date.today().strftime("%Y-%m-%d")
    success, failed = load_daily_stats()
    
    if is_success:
        success += 1
    else:
        failed += 1
        
    with open(DAILY_STATS_FILE, "w") as f:
        f.write(f"{today}\n{success}\n{failed}")
    
    return success, failed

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
        "error_maintenance": "🙏 **نعتذر عن الإزعاج**\n\nعزيزي المستخدم، نعمل حالياً على تحسين خدمة التحميل من **فيسبوك** و**بينترست**، وهي غير متاحة مؤقتاً بسبب تحديثات تقنية.\n\n✅ **ولكن يمكنك الآن التحميل بكل سهولة من:**\n🎵 تيك توك | 🐦 تويتر (X) | 📸 إنستغرام\n\nنعدك بعودة فيسبوك وبينترست قريباً جداً. شكراً لتفهمك! 💙",
        "video_btn": "🎬 فيديو {} (~{}MB)",
        "audio_btn": "🎵 صوت فقط (MP3)",
        "website_msg": "🌐 **زيارة الموقع**\n\nاضغط على الزر أدناه للانتقال إلى موقعنا الرسمي وتجربة مميزة:",
        "visit_btn": "🌐 زيارة VexVid",
        "choose_lang": "👋 Choose your language | اختر لغتك",
        "rate_question": "⭐ كيف تقيّم تجربة التنزيل اليوم؟",
        "rate_5": "⭐⭐⭐⭐⭐ ممتازة",
        "rate_3": "⭐⭐⭐ جيدة",
        "rate_1": "⭐ سيئة",
        "rate_thanks_5": "✅ شكراً لتقييمك! نتمنى لك تجربة ممتازة.",
        "rate_thanks_3": "✅ شكراً لتقييمك! سنعمل على تحسين الخدمة.",
        "rate_thanks_1": "❌ نأسف لسماع ذلك. يرجى كتابة سبب عدم رضاك وسنعمل على تحسين الخدمة.",
        "rate_feedback_prompt": "📝 اكتب شكواك أو سبب عدم رضاك:",
        "complaint_thanks": "✅ شكراً لك على تقديم شكواك.\n\nنحن نأسف لسماع ذلك، وسنعمل جاهدين على حل المشكلة لتحسين تجربة التنزيل في المرة القادمة.\n\n💙 شكراً لتفهمك."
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
        "error_maintenance": "🙏 **We apologize for the inconvenience**\n\nDear user, we are currently improving our download service for **Facebook** and **Pinterest**, which are temporarily unavailable due to technical updates.\n\n✅ **But you can now download easily from:**\n🎵 TikTok | 🐦 Twitter (X) | 📸 Instagram\n\nWe promise to bring back Facebook and Pinterest very soon. Thank you for your understanding! 💙",
        "video_btn": "🎬 Video {} (~{}MB)",
        "audio_btn": "🎵 Audio only (MP3)",
        "website_msg": "🌐 **Visit Website**\n\nClick the button below to visit our official website:",
        "visit_btn": "🌐 Visit VexVid",
        "choose_lang": "👋 Choose your language | اختر لغتك",
        "rate_question": "⭐ How would you rate your download experience today?",
        "rate_5": "⭐⭐⭐⭐⭐ Excellent",
        "rate_3": "⭐⭐⭐ Good",
        "rate_1": "⭐ Bad",
        "rate_thanks_5": "✅ Thank you for your feedback! Enjoy.",
        "rate_thanks_3": "✅ Thank you for your feedback! We'll improve the service.",
        "rate_thanks_1": "❌ We're sorry to hear that. Please tell us the reason and we'll improve.",
        "rate_feedback_prompt": "📝 Please write your complaint or reason for dissatisfaction:",
        "complaint_thanks": "✅ Thank you for submitting your complaint.\n\nWe are sorry to hear that, and we will work hard to fix the issue for a better download experience next time.\n\n💙 Thank you for your understanding."
    }
}

def get_text(context, key, *args):
    lang = context.user_data.get("lang", "ar")
    text = TEXTS[lang].get(key, TEXTS[lang].get(key, ""))
    if args:
        return text.format(*args)
    return text

def get_lang_btn():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")],
        [InlineKeyboardButton("🇸🇦 العربية", callback_data="lang_ar")]
    ])

def get_rating_btn(context):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(get_text(context, "rate_5"), callback_data="rate_5")],
        [InlineKeyboardButton(get_text(context, "rate_3"), callback_data="rate_3")],
        [InlineKeyboardButton(get_text(context, "rate_1"), callback_data="rate_1")]
    ])

async def delete_last_bot_msg(update, context):
    msg_id = context.user_data.get("last_bot_msg_id")
    if msg_id:
        try:
            await context.bot.delete_message(chat_id=update.effective_chat.id, message_id=msg_id)
        except Exception:
            pass
    context.user_data["last_bot_msg_id"] = None

async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ هذا الأمر مخصص للمطور فقط.")
        return
    
    success, failed = load_daily_stats()
    total_users = len(load_stats())
    today = datetime.date.today().strftime("%Y-%m-%d")
    
    await update.message.reply_text(
        f"📊 **إحصائيات VexVid لليوم ({today}):**\n\n"
        f"✅ نجاحات: {success}\n"
        f"❌ فشل: {failed}\n\n"
        f"👥 إجمالي المستخدمين الكلي: {total_users}\n"
        f"📈 إجمالي العمليات اليوم: {success + failed}"
    )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    data = load_stats()
    is_new_user = str(user_id) not in data
    
    if is_new_user:
        data[str(user_id)] = {"success": 0, "failed": 0}
        save_stats(data)
        
        try:
            total_users = len(data)
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"🔔 **مستخدم جديد دخل البوت!**\n"
                     f"👤 الاسم: {update.effective_user.first_name}\n"
                     f"🆔 المعرف: {user_id}\n"
                     f"📊 الإجمالي الكلي: {total_users} مستخدم."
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
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(get_text(context, "visit_btn"), url=WEBSITE_URL)]]),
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
    if context.user_data.get("awaiting_complaint"):
        await handle_complaint(update, context)
        return

    user_id = update.effective_user.id
    await delete_last_bot_msg(update, context)
    await asyncio.sleep(0.5)

    original_url = update.message.text.strip()
    if not original_url.startswith("http"):
        await update.message.reply_text(get_text(context, "error_url"))
        return

    if "facebook.com" in original_url or "fb.watch" in original_url or "pinterest.com" in original_url or "pin.it" in original_url:
        await update.message.reply_text(
            get_text(context, "error_maintenance"),
            parse_mode="Markdown"
        )
        return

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
            success_count, failed_count = update_daily_stats(False)
            try:
                await context.bot.send_message(
                    chat_id=ADMIN_ID,
                    text=f"❌ **فشل تحليل فيديو!**\n"
                         f"👤 المستخدم: {user_id}\n"
                         f"🔗 الرابط: {original_url[:50]}\n"
                         f"📊 اليوم: {success_count} نجاح، {failed_count} فشل."
                )
            except Exception:
                pass
            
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
        
        qualities = data.get("available_qualities", [])
        if len(qualities) > 1:
            qualities = qualities[1:]
        
        keyboard = []
        for q in qualities:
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
            success_count, failed_count = update_daily_stats(False)
            try:
                await context.bot.send_message(
                    chat_id=ADMIN_ID,
                    text=f"❌ **فشل طلب تحميل!**\n"
                         f"👤 المستخدم: {query.from_user.id}\n"
                         f"📊 اليوم: {success_count} نجاح، {failed_count} فشل."
                )
            except Exception:
                pass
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

                success_count, failed_count = update_daily_stats(True)
                try:
                    await context.bot.send_message(
                        chat_id=ADMIN_ID,
                        text=f"✅ **نجاح تحميل فيديو!**\n"
                             f"👤 المستخدم: {query.from_user.id}\n"
                             f"📦 الحجم: {size_mb} ميجا\n"
                             f"📊 اليوم: {success_count} نجاح، {failed_count} فشل."
                    )
                except Exception:
                    pass

                if size_mb <= 49:
                    await query.edit_message_text(get_text(context, "sending"))
                    # ⬇️⬇️⬇️ إلغاء الانتظار الطويل: نحاول تحميل الفيديو مباشرة ⬇️⬇️⬇️
                    await asyncio.sleep(2)  # انتظار ثانيتين فقط
                    try:
                        async with httpx.AsyncClient() as client:
                            file_resp = await client.get(link, follow_redirects=True)
                            file_bytes = file_resp.content
                            
                            if is_audio:
                                await query.message.reply_audio(
                                    audio=io.BytesIO(file_bytes),
                                    filename="audio.mp3",
                                    caption=get_text(context, "here_is_audio")
                                )
                            else:
                                # ⬇️⬇️⬇️ محاولة إرسال الفيديو مرتين، وإذا فشل يرسله كمستند ⬇️⬇️⬇️
                                try:
                                    await query.message.reply_video(
                                        video=io.BytesIO(file_bytes), 
                                        caption=get_text(context, "here_is_video")
                                    )
                                except Exception:
                                    await asyncio.sleep(2)
                                    try:
                                        await query.message.reply_video(
                                            video=io.BytesIO(file_bytes), 
                                            caption=get_text(context, "here_is_video")
                                        )
                                    except Exception:
                                        await query.message.reply_document(
                                            document=io.BytesIO(file_bytes), 
                                            filename="video.mp4",
                                            caption=get_text(context, "here_is_video")
                                        )
                        await query.message.delete()
                        await query.message.reply_text(
                            get_text(context, "rate_question"),
                            reply_markup=get_rating_btn(context)
                        )
                    except Exception as e:
                        logging.error(f"Telegram upload failed: {e}")
                        await query.edit_message_text(
                            get_text(context, "ready", size_mb, link),
                            disable_web_page_preview=True
                        )
                else:
                    await query.edit_message_text(
                        get_text(context, "ready", size_mb, link),
                        disable_web_page_preview=True
                    )
                return
            elif status == "failed":
                success_count, failed_count = update_daily_stats(False)
                await query.edit_message_text(get_text(context, "error_generic"))
                return
        except Exception:
            continue
    await query.edit_message_text(get_text(context, "error_generic"))

async def handle_rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "rate_5":
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"⭐⭐⭐⭐⭐ **تقييم ممتاز!**\n"
                     f"👤 المستخدم: {query.from_user.id}\n"
                     f"✅ العميل راضٍ جداً عن تجربة التنزيل."
            )
        except Exception:
            pass
        await query.edit_message_text(get_text(context, "rate_thanks_5"))
    
    elif query.data == "rate_3":
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"⭐⭐⭐ **تقييم جيد**\n"
                     f"👤 المستخدم: {query.from_user.id}\n"
                     f"✅ العميل راضٍ بشكل متوسط."
            )
        except Exception:
            pass
        await query.edit_message_text(get_text(context, "rate_thanks_3"))
    
    elif query.data == "rate_1":
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"⭐ **تقييم سيء!**\n"
                     f"👤 المستخدم: {query.from_user.id}\n"
                     f"❌ العميل غير راضٍ عن تجربة التنزيل."
            )
        except Exception:
            pass
        await query.edit_message_text(get_text(context, "rate_thanks_1"))
        context.user_data["awaiting_complaint"] = True
        await query.message.reply_text(get_text(context, "rate_feedback_prompt"))

async def handle_complaint(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("awaiting_complaint"):
        complaint_text = update.message.text
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"📝 **شكوى جديدة!**\n"
                     f"👤 المستخدم: {update.effective_user.id}\n"
                     f"💬 السبب: {complaint_text}"
            )
        except Exception:
            pass
        context.user_data["awaiting_complaint"] = False
        await update.message.reply_text(get_text(context, "complaint_thanks"))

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
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))
    application.add_handler(CallbackQueryHandler(set_language, pattern="^lang_|^change_lang$"))
    application.add_handler(CallbackQueryHandler(handle_rating, pattern="^rate_"))
    application.add_handler(CallbackQueryHandler(handle_quality))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_complaint))
    
    threading.Thread(target=run_dummy_server, daemon=True).start()
    
    print("Bot is starting...")
    application.run_polling()

if __name__ == "__main__":
    main()
