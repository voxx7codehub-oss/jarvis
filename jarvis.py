#!/usr/bin/env python3
"""
JARVIS - Personal AI Assistant & Media Launcher
Voice & Command-controlled website launcher with file management
"""

import sys
import io
import time
import threading
from pathlib import Path

# Fix Unicode encoding for Windows console (do not replace stdout after it may be closed)
if sys.platform == "win32" and not getattr(sys.stdout, "encoding", None):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')


try:
    from dotenv import load_dotenv
except ImportError:
    print("Missing dotenv. Installing...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "python-dotenv"])
    from dotenv import load_dotenv

try:
    import numpy as np
    import sounddevice as sd
except ImportError:
    print("Missing audio libraries. Installing...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "numpy sounddevice"])
    import numpy as np
    import sounddevice as sd

# Load environment
load_dotenv(Path(__file__).resolve().parent / ".env")

# Import modules
from config import (
    SAMPLE_RATE, BLOCK_MS, CHANNELS, SPIKE_RATIO, COOLDOWN_S,
    MIN_DOUBLE_GAP_S, MAX_DOUBLE_GAP_S, RETRIGGER_RATIO,
    NOISE_FLOOR_ALPHA, MIN_RMS, QUIET_GATE_MULT, WEBSITES, STAGGER_DELAY
)
from utils import (
    log, open_website, find_chrome, load_env_file, save_website_config,
    load_website_config, list_project_files, read_project_file, edit_project_file
)


# ═══════════════════════════════════════════════════════════════════════════
# ▌ AUDIO DETECTION
# ═══════════════════════════════════════════════════════════════════════════

def calculate_block_samples() -> int:
    """Calculate audio block size"""
    return max(int(SAMPLE_RATE * BLOCK_MS / 1000), 1)


def get_rms(block: np.ndarray) -> float:
    """Calculate RMS (loudness) of audio block"""
    if block.ndim > 1:
        block = np.mean(block.astype(np.float64), axis=1)
    else:
        block = block.astype(np.float64)
    return float(np.sqrt(np.mean(block**2))) if block.size > 0 else 0.0


# ═══════════════════════════════════════════════════════════════════════════
# ▌ WEBSITE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

def open_all_websites() -> None:
    """Open all enabled websites"""
    count = 0
    for key, site in WEBSITES.items():
        if site.enabled:
            open_website(site)
            count += 1
            time.sleep(STAGGER_DELAY)
    log.info(f"✅ Opened {count}/{len(WEBSITES)} websites")


def open_category(category: str) -> None:
    """Open all websites in a category"""
    count = 0
    for site in WEBSITES.values():
        if site.category == category and site.enabled:
            open_website(site)
            count += 1
            time.sleep(STAGGER_DELAY * 0.5)
    if count == 0:
        log.warning(f"❌ No websites found in category: {category}")
    else:
        log.info(f"✅ Opened {count} websites from category '{category}'")


def list_websites() -> None:
    """List all websites by category"""
    print("\n📚 WEBSITE CATALOG\n")
    
    categories = {}
    for key, site in WEBSITES.items():
        if site.category not in categories:
            categories[site.category] = []
        categories[site.category].append((key, site))

    for category, sites in sorted(categories.items()):
        icons = {
            "streaming": "🎬",
            "music": "🎵",
            "business": "💼",
            "news": "📰",
            "social": "📱",
            "gaming": "🎮",
            "sports": "⚽",
            "crypto": "💰",
            "productivity": "🛠️",
        }
        icon = icons.get(category, "📌")
        print(f"\n{icon} {category.upper()}")
        print("─" * 60)
        
        for key, site in sites:
            status = "✅" if site.enabled else "❌"
            print(f"  {status} {site.name:<30} ({key})")


def toggle_website(action: str, key: str) -> bool:
    """Enable/disable a website"""
    if key not in WEBSITES:
        log.error(f"❌ Website '{key}' not found")
        return False
    
    if action == "enable":
        WEBSITES[key].enabled = True
        log.info(f"✅ Enabled {WEBSITES[key].name}")
    elif action == "disable":
        WEBSITES[key].enabled = False
        log.info(f"❌ Disabled {WEBSITES[key].name}")
    
    save_website_config(WEBSITES)
    return True


# ═══════════════════════════════════════════════════════════════════════════
# ▌ CLAP DETECTION
# ═══════════════════════════════════════════════════════════════════════════

def listen_for_claps() -> int:
    """Main clap detection loop"""
    blocksize = calculate_block_samples()
    noise_floor = 1e-4
    last_logged = 0.0
    first_clap_time = None
    spike_armed = True
    triggered_once = False

    log.info(f"🎤 Listening for double-claps...")
    log.info(f"   Gap: {MIN_DOUBLE_GAP_S}s–{MAX_DOUBLE_GAP_S}s")
    log.info(f"   Rate: {SAMPLE_RATE}Hz | Block: {BLOCK_MS}ms")
    log.info(f"   Press Ctrl+C to stop")
    log.info("")

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="float32",
            blocksize=blocksize,
        ) as stream:
            while True:
                data, overflowed = stream.read(blocksize)
                if overflowed:
                    log.warning("⚠️  Audio overflow")

                level = get_rms(data)
                quiet_gate = noise_floor * QUIET_GATE_MULT

                if level < quiet_gate:
                    noise_floor = NOISE_FLOOR_ALPHA * noise_floor + (1 - NOISE_FLOOR_ALPHA) * level
                    noise_floor = max(noise_floor, 1e-7)

                threshold = max(noise_floor * SPIKE_RATIO, MIN_RMS)
                now = time.monotonic()
                retrigger_level = threshold * RETRIGGER_RATIO

                if level < retrigger_level:
                    spike_armed = True

                if (spike_armed and level >= threshold and (now - last_logged) >= COOLDOWN_S):
                    spike_armed = False

                    if first_clap_time is None:
                        first_clap_time = now
                    else:
                        gap = now - first_clap_time
                        if MIN_DOUBLE_GAP_S <= gap <= MAX_DOUBLE_GAP_S:
                            first_clap_time = None
                            last_logged = now

                            if not triggered_once:
                                triggered_once = True
                                log.info(f"👏 DOUBLE CLAP DETECTED! (gap={gap:.3f}s)")
                                log.info(f"🚀 Launching digital ecosystem...")
                                threading.Thread(target=open_all_websites, daemon=True).start()
                        else:
                            first_clap_time = now

    except KeyboardInterrupt:
        log.info("✋ Stopped by user")
        return 0
    except Exception as e:
        log.error(f"❌ Error: {e}")
        return 1

    return 0


# ═══════════════════════════════════════════════════════════════════════════
# ▌ FILE MANAGEMENT CLI
# ═══════════════════════════════════════════════════════════════════════════

def manage_files(command: str, *args) -> int:
    """Manage project files"""
    if command == "list":
        files = list_project_files()
        print("\n📁 Project Files:")
        for i, f in enumerate(files, 1):
            print(f"  {i}. {f}")
        return 0
    
    elif command == "read":
        if not args:
            log.error("Usage: python jarvis.py files read <filename>")
            return 1
        content = read_project_file(args[0])
        print(f"\n📄 Content of {args[0]}:\n")
        print(content)
        return 0
    
    elif command == "edit":
        if len(args) < 2:
            log.error("Usage: python jarvis.py files edit <filename> <new_content>")
            return 1
        if edit_project_file(args[0], " ".join(args[1:])):
            return 0
        return 1
    
    else:
        log.error(f"Unknown file command: {command}")
        return 1


# ═══════════════════════════════════════════════════════════════════════════
# ▌ CLI INTERFACE
# ═══════════════════════════════════════════════════════════════════════════

def show_help() -> None:
    """Show help menu"""
    print("""
╔══════════════════════════════════════════════════════════════════╗
║              JARVIS - Digital Ecosystem Launcher                 ║
╠══════════════════════════════════════════════════════════════════╣
║                                                                  ║
║ WEBSITE COMMANDS:                                                ║
║  open <site>               ▶ Open one website (e.g., netflix)    ║
║  openall                   ▶ Open all enabled websites           ║
║  list                      ▶ Show all available websites         ║
║  category <name>           ▶ Open category (music, crypto, etc)  ║
║  enable <site>             ▶ Enable a website                    ║
║  disable <site>            ▶ Disable a website                   ║
║                                                                  ║
║ CLAP DETECTION:                                                  ║
║  listen                    ▶ Double-clap activation              ║
║                                                                  ║
║ FILE MANAGEMENT:                                                 ║
║  files list                ▶ List all project files              ║
║  files read <file>         ▶ Read file content                   ║
║  files edit <file> <text>  ▶ Edit file                           ║
║                                                                  ║
║ EXAMPLES:                                                        ║
║  python jarvis.py open youtube                                   ║
║  python jarvis.py listen                                         ║
║  python jarvis.py files list                                     ║
║  python jarvis.py category music                                 ║
║                                                                  ║
╚══════════════════════════════════════════════════════════════════╝
    """)


def main() -> int:
    """Main entry point"""
    if len(sys.argv) < 2:
        show_help()
        return 0

    command = sys.argv[1].lower()

    # Website Commands
    if command == "listen":
        return listen_for_claps()
    
    elif command == "open":
        if len(sys.argv) < 3:
            log.error("❌ Usage: python jarvis.py open <website_key>")
            log.info("Example: python jarvis.py open netflix")
            return 1
        website_key = sys.argv[2].lower()
        if website_key not in WEBSITES:
            log.error(f"❌ Website '{website_key}' not found")
            list_websites()
            return 1
        log.info(f"🌐 Opening {WEBSITES[website_key].name}...")
        open_website(WEBSITES[website_key])
        return 0
    
    elif command == "openall":
        log.info("📱 Opening all websites...")
        open_all_websites()
        return 0
    
    elif command == "list":
        list_websites()
        return 0
    
    elif command == "enable":
        if len(sys.argv) < 3:
            log.error("Usage: python jarvis.py enable <website_key>")
            return 1
        return 0 if toggle_website("enable", sys.argv[2]) else 1
    
    elif command == "disable":
        if len(sys.argv) < 3:
            log.error("Usage: python jarvis.py disable <website_key>")
            return 1
        return 0 if toggle_website("disable", sys.argv[2]) else 1
    
    elif command == "category":
        if len(sys.argv) < 3:
            log.error("Usage: python jarvis.py category <category_name>")
            return 1
        open_category(sys.argv[2])
        return 0
    
    # File Management Commands
    elif command == "files":
        if len(sys.argv) < 3:
            log.error("Usage: python jarvis.py files <list|read|edit>")
            return 1
        return manage_files(sys.argv[2], *sys.argv[3:])
    
    else:
        log.error(f"❌ Unknown command: {command}")
        show_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
