
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from urllib.parse import urlparse

app = FastAPI(
    title="VexVid API",
    description="Shared video processing engine",
    version="0.1.0"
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

@app.get("/")
def home():
    return {
        "name": "VexVid API",
        "status": "running",
        "version": "0.1.0"
    }

@app.get("/health")
def health():
    return {"status": "healthy"}

@app.post("/api/analyze")
def analyze_video(request: AnalyzeRequest):
    url = request.url.strip()

    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        if parsed.scheme != "https" or not host:
            raise ValueError()

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid URL"
        )

    platform = None

    for domain, name in PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            platform = name
            break

    if not platform:
        raise HTTPException(
            status_code=400,
            detail="Platform not supported"
        )

    return {
        "success": True,
        "platform": platform,
        "status": "adapter_not_configured",
        "message": "Platform detected. Processing adapter is not connected yet."
    }
