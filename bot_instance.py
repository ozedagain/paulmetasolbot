import os
import telebot
from telebot import TeleBot


def load_env_from_file(env_paths=None) -> None:
    """Load environment variables from env.txt and .env files without external deps."""
    if env_paths is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        env_paths = [
            os.path.join(base_dir, "env.txt"),
            os.path.join(base_dir, ".env"),
            os.path.join(base_dir, "env"),
        ]

    for env_path in env_paths:
        try:
            if not env_path or not os.path.exists(env_path):
                continue
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' not in line:
                        continue
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = value
        except Exception:
            # Fail open: if an env file cannot be parsed, we skip it
            continue


# Try to load variables from local env files (env.txt preferred)
load_env_from_file()

# Telegram bot token
bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# Basic token validation: prevents starting with an obviously invalid/missing token
if not bot_token or ":" not in bot_token:
    print("❌ ERROR: Missing TELEGRAM_BOT_TOKEN environment variable!")
    print("📝 Setup Instructions:")
    print("1. Create a .env file in the project root")
    print("2. Add: TELEGRAM_BOT_TOKEN=your_bot_token_here")
    print("3. Add: TELEGRAM_GROUP_CHAT_ID=your_group_id_here")
    print("4. Or set environment variables directly on your server")
    print("5. Get your bot token from @BotFather on Telegram")
    print("6. Get your group ID by adding @userinfobot to your group")
    print("⚠️  SECURITY WARNING: Never hardcode API keys in your source code!")
    raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable. Set it (or create a .env file).")

bot = telebot.TeleBot(bot_token, parse_mode='HTML')
