"""Central image configuration for bot screens.

Keep the image files in this same directory. Change a filename below to update
the artwork used by that screen; no other source file needs to be edited.
"""

from pathlib import Path


IMAGE_DIRECTORY = Path(__file__).resolve().parent

# These are the six first-level sections on the home menu.
IMAGE_PATHS = {
    "start": "medge.png",
    "main_menu": "image.png",
    "change_chain": "medge.png",
    "buy_sell": "buy_sell.png",
    "swap": "swap.png",
    "security": "security.png",
    "wallet": "wallet.png",
    "connect_wallet": "connect.png",
}


def get_image_path(section: str) -> Path | None:
    """Return the configured local image for a screen, when it exists."""
    filename = IMAGE_PATHS.get(section)
    if not filename:
        return None
    image_path = IMAGE_DIRECTORY / filename
    return image_path if image_path.is_file() else None


def send_section_message(bot, chat_id, section, text, reply_markup=None, parse_mode="HTML"):
    """Send a section as a photo caption, or text-only if its image is missing."""
    image_path = get_image_path(section)
    if image_path:
        try:
            with image_path.open("rb") as photo:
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
