from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from urllib.parse import urlparse
from collections import defaultdict, deque
from threading import Lock, Thread, Condition, Event
from typing import Optional
import yt_dlp
import os
import shutil
import tempfile
import glob
import time
import logging
import uuid
import re

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vexvid")

app = FastAPI(title="VexVid API", description="Shared video processing engine", version="1.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://vexvid.pages.dev"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    expose_headers=["Content-Length", "Content-Disposition"]
)

PLATFORMS = {
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "tiktok.com": "TikTok",
    "x.com": "X",
    "twitter.com": "X",
    "pinterest.com": "Pinterest",
    "pin.it": "Pinterest",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "m.youtube.com": "YouTube"
}

MAX_FILE_SIZE = 200 * 1024 * 1024
STANDARD_QUALITIES = [2160, 1440, 1080, 720, 480, 360, 240]
request_history = defaultdict(deque)
rate_lock = Lock()

MAX_CONCURRENT_DOWNLOADS = 2
JOB_TTL_SECONDS = 30 * 60
jobs = {}
pending_jobs = deque()
jobs_lock = Lock()
jobs_condition = Condition(jobs_lock)
workers_started = False


def check_rate_limit(ip, action):
    limits = {"analyze": (100, 60), "download": (30, 60)}
    maximum, period = limits[action]
    now = time.time()

    with rate_lock:
        history = request_history[(ip, action)]
        while history and now - history[0] > period:
            history.popleft()
        if len(history) >= maximum:
            raise HTTPException(status_code=429, detail="Too many requests. Please wait and try again.")
        history.append(now)


def get_client_ip(request):
    return request.client.host if request.client else "unknown"


def detect_platform(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            return None
        if parsed.port not in (None, 443) or not parsed.path:
            return None
        for domain, name in PLATFORMS.items():
            if host == domain or host.endswith("." + domain):
                return name
    except Exception:
        return None
    return None


def validate_url(url):
    if not url or len(url) > 2048:
        raise HTTPException(status_code=400, detail="Invalid URL")
    platform = detect_platform(url)
    if not platform:
        raise HTTPException(status_code=400, detail="Unsupported or invalid URL")
    return platform


class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


class DownloadRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)
    quality: str = Field(default="best", max_length=10)
    source_height: Optional[int] = Field(default=None, ge=200, le=10000)
    audio_only: bool = False


class DownloadControlRequest(BaseModel):
    action: str = Field(min_length=4, max_length=8)


class DownloadCancelled(Exception):
    pass


def wait_until_resumed(job_id):
    with jobs_condition:
        job = jobs.get(job_id)
        if not job:
            raise DownloadCancelled()
        resume_event = job["resume_event"]
        cancel_event = job["cancel_event"]

    while not resume_event.wait(0.25):
        if cancel_event.is_set():
            raise DownloadCancelled()

    if cancel_event.is_set():
        raise DownloadCancelled()


def yt_progress_hook(job_id, status):
    if status.get("status") == "downloading":
        wait_until_resumed(job_id)


def get_video_info(url):
    if "tiktok.com" in url:
        match = re.search(r'/v/(\d+)', url)
        if match:
            video_id = match.group(1)
            url = f"https://www.tiktok.com/@user/video/{video_id}"
            logger.info(f"Cleaned TikTok URL to: {url}")
    
    if "instagram.com" in url or "facebook.com" in url:
        try:
            parsed = urlparse(url)
            url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            logger.info(f"Cleaned URL to: {url}")
        except Exception:
            pass

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Mobile/15E148 Safari/604.1",
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "web"]
            }
        }
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def get_quality_map(info):
    available_heights = set()
    for item in info.get("formats", []):
        if item.get("vcodec") == "none":
            continue
        height = item.get("height")
        if isinstance(height, int) and height >= 200:
            available_heights.add(height)

    quality_map = {}
    for actual_height in available_heights:
        standard = min(STANDARD_QUALITIES, key=lambda value: (abs(value - actual_height), -value))
        current = quality_map.get(standard)
        if current is None or abs(actual_height - standard) < abs(current - standard):
            quality_map[standard] = actual_height
    return quality_map


def get_quality_size(info, actual_height):
    sizes = []
    for item in info.get("formats", []):
        if item.get("vcodec") == "none" or item.get("height") != actual_height:
            continue
        size = item.get("filesize") or item.get("filesize_approx")
        if isinstance(size, (int, float)) and size > 0:
            sizes.append(int(size))
    if sizes:
        return max(sizes)

    fallback = info.get("filesize") or info.get("filesize_approx")
    if isinstance(fallback, (int, float)) and fallback > 0:
        return int(fallback)
    return None


def format_quality_list(info, quality_map):
    return [
        {
            "value": str(standard),
            "label": f"{standard}p",
            "source_height": actual,
            "size_bytes": get_quality_size(info, actual)
        }
        for standard, actual in sorted(quality_map.items(), reverse=True)
    ]


def prune_old_jobs_locked():
    now = time.time()
    expired_ids = [
        job_id for job_id, job in jobs.items()
        if job["state"] in ("ready", "failed", "cancelled")
        and now - job["updated_at"] > JOB_TTL_SECONDS
    ]
    for job_id in expired_ids:
        job = jobs.pop(job_id, None)
        if job and job.get("temp_dir"):
            shutil.rmtree(job["temp_dir"], ignore_errors=True)


def build_format_selector(quality, standard_height, requested_source_height):
    if quality == "best":
        return "best[acodec!=none][vcodec!=none]/best"

    target_height = requested_source_height or standard_height
    if not target_height:
        return "best[acodec!=none][vcodec!=none]/best"

    return f"best[height<={target_height}][acodec!=none][vcodec!=none]/bestvideo[height<={target_height}]+bestaudio/best"


def perform_download(job_id, payload):
    temp_dir = None
    try:
        wait_until_resumed(job_id)
        url = payload["url"]
        audio_only = payload.get("audio_only", False)
        quality = payload["quality"]
        standard_height = payload["standard_height"]
        requested_source_height = payload["source_height"]

        if audio_only:
            format_selector = "bestaudio/best"
        else:
            info = get_video_info(url)
            if not info:
                raise Exception("Video information unavailable")
            if quality == "best":
                format_selector = build_format_selector(quality, standard_height, requested_source_height)
            else:
                quality_map = get_quality_map(info)
                actual_height = requested_source_height or quality_map.get(standard_height) or standard_height
                logger.info("Job %s requested quality: %sp; using flexible selector", job_id, actual_height)
                format_selector = build_format_selector(quality, standard_height, actual_height)

        with jobs_condition:
            job = jobs.get(job_id)
            if not job:
                raise DownloadCancelled()
            if job["cancel_event"].is_set():
                raise DownloadCancelled()
            if job["state"] != "paused":
                job["state"] = "processing"

        temp_dir = tempfile.mkdtemp(prefix="vexvid_")
        options = {
            "format": format_selector,
            "outtmpl": os.path.join(temp_dir, "%(title).80s.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "max_filesize": MAX_FILE_SIZE,
            "continuedl": True,
            "progress_hooks": [lambda status: yt_progress_hook(job_id, status)],
            "follow_redirect": True,
            "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Mobile/15E148 Safari/604.1",
        }
        
        if not audio_only:
            options["merge_output_format"] = "mp4"
            options["postprocessors"] = [{
                'key': 'FFmpegVideoConvertor',
                'preferedformat': 'mp4',
            }]

        with yt_dlp.YoutubeDL(options) as ydl:
            wait_until_resumed(job_id)
            ydl.extract_info(url, download=True)

        # ⬇️⬇️⬇️ الحل الجذري: التحقق الفعلي من اكتمال الملف ⬇️⬇️⬇️
        # ننتظر حتى يظهر ملف mp4 نهائي بحجم أكبر من 0 (وليس ملفاً مؤقتاً)
        final_file = None
        for _ in range(30):  # 30 ثانية كحد أقصى
            candidates = [
                path for path in glob.glob(os.path.join(temp_dir, "*"))
                if os.path.isfile(path) 
                and not path.endswith((".part", ".ytdl", ".m4a", ".mp3", ".webm"))
                and path.endswith(".mp4")
            ]
            if candidates:
                largest = max(candidates, key=os.path.getsize)
                if os.path.getsize(largest) > 0:
                    final_file = largest
                    break
            time.sleep(1)
        # ⬆️⬆️⬆️ نهاية التحقق الفعلي ⬆️⬆️⬆️

        if not final_file:
            # إذا لم نجد ملف mp4، نأخذ أكبر ملف غير مؤقت
            files = [
                path for path in glob.glob(os.path.join(temp_dir, "*"))
                if os.path.isfile(path) and not path.endswith((".part", ".ytdl"))
            ]
            if not files:
                raise Exception("Downloaded file not found")
            final_file = max(files, key=os.path.getsize)

        filepath = final_file
        file_size = os.path.getsize(filepath)
        if file_size == 0 or file_size > MAX_FILE_SIZE:
            raise Exception("Invalid downloaded file size")

        with jobs_condition:
            job = jobs.get(job_id)
            if not job or job["cancel_event"].is_set():
                raise DownloadCancelled()
            job["state"] = "ready"
            job["filepath"] = filepath
            job["filename"] = os.path.basename(filepath)
            job["file_size"] = file_size
            job["temp_dir"] = temp_dir
            job["updated_at"] = time.time()
            jobs_condition.notify_all()

        logger.info("Job %s is ready (%s bytes)", job_id, file_size)

    except DownloadCancelled:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        with jobs_condition:
            job = jobs.get(job_id)
            if job:
                job["state"] = "cancelled"
                job["temp_dir"] = None
                job["updated_at"] = time.time()
                jobs_condition.notify_all()
        logger.info("Job %s was cancelled", job_id)

    except Exception as exc:
        logger.exception("Download job %s failed", job_id)
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        detail = exc.detail if isinstance(exc, HTTPException) else "Download failed. Please try another video or quality."
        with jobs_condition:
            job = jobs.get(job_id)
            if job:
                if job["cancel_event"].is_set():
                    job["state"] = "cancelled"
                else:
                    job["state"] = "failed"
                    job["error"] = detail
                job["updated_at"] = time.time()
                jobs_condition.notify_all()


def download_worker():
    while True:
        with jobs_condition:
            while not pending_jobs:
                jobs_condition.wait()
            job_id = pending_jobs.popleft()
            job = jobs.get(job_id)
            if not job:
                continue
            if job["cancel_event"].is_set():
                job["state"] = "cancelled"
                job["updated_at"] = time.time()
                continue
            if job["state"] != "paused":
                job["state"] = "processing"
            job["updated_at"] = time.time()
            payload = dict(job["payload"])
        perform_download(job_id, payload)


def start_download_workers():
    global workers_started
    with jobs_condition:
        if workers_started:
            return
        workers_started = True
        for index in range(MAX_CONCURRENT_DOWNLOADS):
            thread = Thread(
                target=download_worker,
                name=f"vexvid-download-{index + 1}",
                daemon=True
            )
            thread.start()
    logger.info("VexVid download queue started with %s workers", MAX_CONCURRENT_DOWNLOADS)


@app.on_event("startup")
def on_startup():
    start_download_workers()


@app.get("/")
def home():
    return {"name": "VexVid API", "status": "running", "version": "1.0.1"}


@app.get("/health")
def health():
    return {"status": "healthy", "download_workers": MAX_CONCURRENT_DOWNLOADS}


@app.post("/api/analyze")
def analyze_video(request: AnalyzeRequest, http_request: Request):
    check_rate_limit(get_client_ip(http_request), "analyze")
    url = request.url.strip()
    platform = validate_url(url)

    try:
        info = get_video_info(url)
        if not info:
            raise Exception("Video information unavailable")
        quality_map = get_quality_map(info)
        return {
            "success": True,
            "platform": platform,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "filesize": info.get("filesize") or info.get("filesize_approx"),
            "available_qualities": format_quality_list(info, quality_map)
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Video analysis failed")
        raise HTTPException(status_code=422, detail="Could not analyze this video. Please try another link.")


@app.post("/api/download")
def create_download_job(request: DownloadRequest, http_request: Request):
    check_rate_limit(get_client_ip(http_request), "download")
    url = request.url.strip()
    validate_url(url)
    quality = request.quality.strip().lower()

    if quality != "best":
        try:
            standard_height = int(quality)
            if standard_height not in STANDARD_QUALITIES:
                raise ValueError()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid video quality")
    else:
        standard_height = None

    if not request.audio_only and request.source_height is not None and standard_height is None:
        raise HTTPException(
            status_code=400,
            detail="A standard quality must be provided with source_height."
        )

    if request.audio_only:
        standard_height = None

    start_download_workers()
    job_id = uuid.uuid4().hex
    payload = {
        "url": url,
        "quality": quality,
        "standard_height": standard_height,
        "source_height": request.source_height,
        "audio_only": request.audio_only
    }

    with jobs_condition:
        prune_old_jobs_locked()
        jobs[job_id] = {
            "state": "queued",
            "payload": payload,
            "created_at": time.time(),
            "updated_at": time.time(),
            "filepath": None,
            "filename": None,
            "file_size": None,
            "temp_dir": None,
            "error": None,
            "resume_event": Event(),
            "cancel_event": Event()
        }
        jobs[job_id]["resume_event"].set()
        pending_jobs.append(job_id)
        jobs_condition.notify()

    logger.info("Created download job %s", job_id)
    return {"success": True, "job_id": job_id, "status": "processing"}


@app.post("/api/download/control/{job_id}")
def control_download(job_id: str, request: DownloadControlRequest):
    action = request.action.lower()
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(status_code=400, detail="Invalid download action.")

    with jobs_condition:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download request not found or expired.")

        if job["state"] in ("failed", "cancelled"):
            return {"success": True, "status": job["state"]}

        if action == "pause":
            if job["state"] in ("queued", "processing"):
                job["resume_event"].clear()
                job["state"] = "paused"
        elif action == "resume":
            job["resume_event"].set()
            if job["state"] == "paused":
                job["state"] = "processing"
        else:
            job["cancel_event"].set()
            job["resume_event"].set()
            if job["state"] == "queued":
                try:
                    pending_jobs.remove(job_id)
                except ValueError:
                    pass
                job["state"] = "cancelled"
            elif job["state"] != "sending":
                job["state"] = "cancelled"
            job["updated_at"] = time.time()

        job["updated_at"] = time.time()
        jobs_condition.notify_all()
        return {"success": True, "status": job["state"]}


@app.get("/api/download/status/{job_id}")
def get_download_status(job_id: str):
    with jobs_condition:
        prune_old_jobs_locked()
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download request not found or expired.")

        if job["state"] == "failed":
            return {
                "success": False,
                "status": "failed",
                "detail": job["error"] or "Download failed."
            }
        if job["state"] == "cancelled":
            return {"success": False, "status": "cancelled"}
        if job["state"] == "paused":
            return {"success": True, "status": "paused"}
        if job["state"] == "ready":
            return {"success": True, "status": "ready", "file_size": job["file_size"]}

        return {"success": True, "status": "processing"}


@app.get("/api/download/file/{job_id}")
def get_download_file(job_id: str):
    with jobs_condition:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download request not found or expired.")
        if job["state"] != "ready" or not job["filepath"]:
            raise HTTPException(status_code=409, detail="The video is not ready yet.")

        filepath = job["filepath"]
        filename = job["filename"]
        temp_dir = job["temp_dir"]
        job["state"] = "sending"
        job["updated_at"] = time.time()

    def finish_file_delivery():
        time.sleep(600)
        shutil.rmtree(temp_dir, ignore_errors=True)
        with jobs_condition:
            jobs.pop(job_id, None)
            jobs_condition.notify_all()

    return FileResponse(
        path=filepath,
        filename=filename,
        media_type="application/octet-stream",
        background=BackgroundTask(finish_file_delivery)
        )
