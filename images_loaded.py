"""Central GitHub image configuration for bot screens."""

from pathlib import Path


IMAGE_DIRECTORY = Path(__file__).resolve().parent

# GitHub-hosted images for the start screen and six home-menu sections.
GITHUB_IMAGE_BASE = "https://github.com/ozedagain/images-for-metasol/blob/main/"
GITHUB_RAW_SUFFIX = "?raw=true"

IMAGE_PATHS = {
    "start": "menu.png",
    "main_menu": "menu.png",
    "buy_sell": "buy_sell.png",
    "change_chain": "change.png",
    "connect_wallet": "connect.png",
    "security": "security.png",
    "swap": "swap.png",
    "wallet": "wallet.png",
}


def get_image_path(section: str) -> str | Path | None:
    """Return the configured GitHub URL, or a local file path when used."""
    filename = IMAGE_PATHS.get(section)
    if not filename:
        return None
    if filename.startswith(("https://", "http://")):
        return filename
    if GITHUB_IMAGE_BASE:
        return f"{GITHUB_IMAGE_BASE}{filename}{GITHUB_RAW_SUFFIX}"
    image_path = IMAGE_DIRECTORY / filename
    return image_path if image_path.is_file() else None


def send_section_message(bot, chat_id, section, text, reply_markup=None, parse_mode="HTML"):
    """Send a section as a photo caption, or text-only if its image is missing."""
    image_source = get_image_path(section)
    if image_source:
        try:
            if isinstance(image_source, str):
                return bot.send_photo(
                    chat_id,
                    image_source,
                    caption=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode,
                )
            with image_source.open("rb") as photo:
                return bot.send_photo(
                    chat_id,
                    photo,
                    caption=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode,
                )
        except Exception:
            # Captions are limited by Telegram; long section text remains usable.
            pass
    return bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode=parse_mode)
