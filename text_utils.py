def html_escape(text: str) -> str:
    """Escape special HTML characters for safe Telegram HTML parse mode."""
    if text is None:
        return ""
    return (
        text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
    )


def code_wrap(text: str) -> str:
    """Wrap the given text in <code> tags after escaping for HTML."""
    return f"<code>{html_escape(text)}</code>"


def telegram_user_label(user) -> str:
    """Return @username, full Telegram name, or the numeric user ID."""
    username = getattr(user, "username", None)
    if username:
        return f"@{username}"

    full_name = " ".join(
        part.strip()
        for part in (
            getattr(user, "first_name", None),
            getattr(user, "last_name", None),
        )
        if isinstance(part, str) and part.strip()
    )
    if full_name:
        return full_name

    user_id = getattr(user, "id", None)
    return f"User {user_id}" if user_id is not None else "Unknown User"


