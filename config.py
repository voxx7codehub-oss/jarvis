"""
JARVIS Configuration Module
Centralized settings and website registry
"""

from dataclasses import dataclass
from pathlib import Path

# Project root
PROJECT_ROOT = Path(__file__).resolve().parent

# Audio Settings
SAMPLE_RATE = 44100
BLOCK_MS = 40
CHANNELS = 1
SPIKE_RATIO = 7.0
COOLDOWN_S = 0.45
MIN_DOUBLE_GAP_S = 0.05
MAX_DOUBLE_GAP_S = 0.35
RETRIGGER_RATIO = 0.55
NOISE_FLOOR_ALPHA = 0.992
MIN_RMS = 0.012
QUIET_GATE_MULT = 2.2

# Files & Paths
ENV_FILE = PROJECT_ROOT / ".env"
LOG_FILE = PROJECT_ROOT / "jarvis.log"
CACHE_DIR = PROJECT_ROOT / ".cache"
DATA_DIR = PROJECT_ROOT / "data"

# Create directories if not exist
CACHE_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

# UI Settings
OPEN_FULLSCREEN = True
USE_SEPARATE_CHROME_PROFILES = False
STAGGER_DELAY = 0.3  # Delay between opening websites


@dataclass
class Website:
    """Website configuration"""
    name: str
    url: str
    enabled: bool = True
    category: str = "general"


# Complete Website Registry
WEBSITES = {
    # 🎬 Streaming
    "netflix": Website("Netflix", "https://www.netflix.com", True, "streaming"),
    "youtube": Website("YouTube", "https://www.youtube.com", True, "streaming"),
    "twitch": Website("Twitch", "https://www.twitch.tv", True, "streaming"),
    "hulu": Website("Hulu", "https://www.hulu.com", True, "streaming"),
    "disney": Website("Disney+", "https://www.disneyplus.com", True, "streaming"),
    "prime": Website("Prime Video", "https://www.primevideo.com", True, "streaming"),
    
    # 🎵 Music
    "spotify": Website("Spotify", "https://open.spotify.com", True, "music"),
    "apple_music": Website("Apple Music", "https://music.apple.com", True, "music"),
    "youtube_music": Website("YouTube Music", "https://music.youtube.com", True, "music"),
    "soundcloud": Website("SoundCloud", "https://soundcloud.com", True, "music"),
    
    # 📰 News & Business
    "bloomberg": Website("Bloomberg", "https://www.bloomberg.com", True, "business"),
    "cnbc": Website("CNBC", "https://www.cnbc.com", True, "business"),
    "reuters": Website("Reuters", "https://www.reuters.com", True, "business"),
    "ft": Website("Financial Times", "https://www.ft.com", True, "business"),
    "wsj": Website("Wall Street Journal", "https://www.wsj.com", True, "business"),
    "marketwatch": Website("MarketWatch", "https://www.marketwatch.com", True, "business"),
    "yahoo_finance": Website("Yahoo Finance", "https://finance.yahoo.com", True, "business"),
    "bbc": Website("BBC News", "https://www.bbc.com", True, "news"),
    "cnn": Website("CNN", "https://www.cnn.com", True, "news"),
    "guardian": Website("The Guardian", "https://www.theguardian.com", True, "news"),
    "nyt": Website("New York Times", "https://www.nytimes.com", True, "news"),
    "fox": Website("Fox News", "https://www.foxnews.com", True, "news"),
    
    # 📱 Social Media
    "twitter": Website("Twitter", "https://www.twitter.com", True, "social"),
    "reddit": Website("Reddit", "https://www.reddit.com", True, "social"),
    "instagram": Website("Instagram", "https://www.instagram.com", True, "social"),
    "tiktok": Website("TikTok", "https://www.tiktok.com", True, "social"),
    "discord": Website("Discord", "https://discord.com/app", True, "social"),
    "linkedin": Website("LinkedIn", "https://www.linkedin.com", True, "social"),
    
    # 🎮 Gaming & Entertainment
    "steam": Website("Steam", "https://www.steampowered.com", True, "gaming"),
    "espn": Website("ESPN", "https://www.espn.com", True, "sports"),
    
    # 💰 Crypto & Trading
    "binance": Website("Binance", "https://www.binance.com/en/trade/BTC_USDT", True, "crypto"),
    "coinbase": Website("Coinbase", "https://www.coinbase.com", True, "crypto"),
    "coinmarketcap": Website("CoinMarketCap", "https://coinmarketcap.com", True, "crypto"),
    "kraken": Website("Kraken", "https://www.kraken.com", True, "crypto"),
    
    # 🛠️ Productivity
    "slack": Website("Slack", "https://slack.com/signin", True, "productivity"),
    "notion": Website("Notion", "https://www.notion.so", True, "productivity"),
    "claude": Website("Claude AI", "https://claude.ai/new", True, "productivity"),
}

