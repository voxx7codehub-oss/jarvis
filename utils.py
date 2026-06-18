"""
JARVIS Utilities Module
Helper functions for file management, logging, and browser control
"""

import logging
import os
import subprocess
import sys
import io
import webbrowser
from pathlib import Path
from typing import Optional
import json

from config import PROJECT_ROOT, LOG_FILE, ENV_FILE, WEBSITES, Website

# Fix Unicode encoding for Windows console
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding='utf-8')
    ]
)
log = logging.getLogger("jarvis")


# ═══════════════════════════════════════════════════════════════════════════
# ▌ FILE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def load_env_file() -> dict:
    """Load environment variables from .env file"""
    if not ENV_FILE.exists():
        log.warning(f"⚠️  .env file not found at {ENV_FILE}")
        return {}
    
    env_vars = {}
    with open(ENV_FILE) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                if "=" in line:
                    key, value = line.split("=", 1)
                    env_vars[key.strip()] = value.strip()
    return env_vars


def save_website_config(websites: dict) -> bool:
    """Save website configuration to JSON"""
    config_file = PROJECT_ROOT / "websites_config.json"
    try:
        config_data = {}
        for key, site in websites.items():
            config_data[key] = {
                "name": site.name,
                "url": site.url,
                "enabled": site.enabled,
                "category": site.category
            }
        with open(config_file, "w") as f:
            json.dump(config_data, f, indent=2)
        log.info(f"✅ Config saved to {config_file}")
        return True
    except Exception as e:
        log.error(f"❌ Failed to save config: {e}")
        return False


def load_website_config() -> Optional[dict]:
    """Load website configuration from JSON"""
    config_file = PROJECT_ROOT / "websites_config.json"
    if not config_file.exists():
        return None
    
    try:
        with open(config_file) as f:
            return json.load(f)
    except Exception as e:
        log.error(f"❌ Failed to load config: {e}")
        return None


def list_project_files() -> list:
    """List all files in the project directory"""
    files = []
    for item in PROJECT_ROOT.iterdir():
        if item.is_file() and not item.name.startswith("."):
            files.append(item.name)
    return sorted(files)


def read_project_file(filename: str) -> str:
    """Read content of a project file"""
    filepath = PROJECT_ROOT / filename
    if not filepath.exists():
        return f"❌ File not found: {filename}"
    
    try:
        with open(filepath, "r") as f:
            return f.read()
    except Exception as e:
        return f"❌ Error reading file: {e}"


def edit_project_file(filename: str, new_content: str) -> bool:
    """Edit a project file"""
    filepath = PROJECT_ROOT / filename
    try:
        with open(filepath, "w") as f:
            f.write(new_content)
        log.info(f"✅ Edited {filename}")
        return True
    except Exception as e:
        log.error(f"❌ Error editing {filename}: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════
# ▌ BROWSER CONTROL
# ═══════════════════════════════════════════════════════════════════════════

def find_chrome() -> Optional[str]:
    """Find Chrome executable"""
    if sys.platform == "win32":
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            path = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(path):
                return path
    return None


def open_website(site: Website) -> bool:
    """Open website in browser"""
    if not site.enabled:
        log.warning(f"⚠️  {site.name} is disabled")
        return False
    
    try:
        chrome = find_chrome()
        if chrome:
            subprocess.Popen(
                [chrome, "--new-window", site.url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        else:
            webbrowser.open(site.url)
        log.info(f"🔗 Opening {site.name}")
        return True
    except Exception as e:
        log.warning(f"⚠️  Failed to open {site.name}: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════
# ▌ LOGGING
# ═══════════════════════════════════════════════════════════════════════════

def get_logger():
    """Get JARVIS logger"""
    return log


def log_action(action: str) -> None:
    """Log an action"""
    log.info(f"📝 {action}")
