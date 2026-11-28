
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from urllib.parse import urlparse
import yt_dlp

app = FastAPI(
    title="VexVid API",
    description="Shared video processing engine",
    version="0.2.0"
)

PLATFORMS = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "tiktok.com": "TikTok",
    "x.com": "X",
    "twitter.com": "X",
    "pinterest.com": "Pinterest"
}


class AnalyzeRequest(BaseModel):
    url: str


def detect_platform(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        if parsed.scheme != "https" or not host:
            return None

        for domain, name in PLATFORMS.items():
            if host == domain or host.endswith("." + domain):
                return name

    except Exception:
        return None

    return None


@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.2.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/api/analyze")
def analyze_video(request: AnalyzeRequest):

    url = request.url.strip()

    platform = detect_platform(url)

    if not platform:
        raise HTTPException(
            status_code=400,
            detail="Unsupported or invalid URL"
        )

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(
                url,
                download=False
            )

        if not info:
            raise Exception("Video information unavailable")

        formats = []

        for item in info.get("formats", []):
            if item.get("vcodec") == "none":
                continue

            formats.append({
                "format_id": item.get("format_id"),
                "ext": item.get("ext"),
                "resolution": item.get("resolution"),
                "height": item.get("height"),
                "filesize": item.get("filesize") or item.get("filesize_approx"),
                "has_audio": item.get("acodec") != "none"
            })

        return {
            "success": True,
            "platform": platform,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "formats": formats[:20]
        }

    except Exception as error:
        raise HTTPException(
            status_code=422,
            detail="Could not extract video: " + str(error)[:300]
        )

