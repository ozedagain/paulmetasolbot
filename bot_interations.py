"""
Enhanced Group Messaging System for Telegram Bot

This module handles all group-to-user messaging functionality with comprehensive media support.
Features:
- Support for all media types (photos, videos, GIFs, documents, audio, etc.)
- Continuous reply mode for multiple messages
- Admin commands for managing reply sessions
- Automatic media type detection and forwarding
- Confirmation messages for successful forwards

Admin Commands:
- /exit_reply - Exit continuous reply mode
- /reply_status - Check current reply status
"""

import os
import time
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from bot_instance import bot
from text_utils import code_wrap, html_escape
import logging

# Attempt to load from env.txt/.env if present (same lightweight loader)
def _load_env_from_file(env_paths=None) -> None:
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
            continue

_load_env_from_file()

# Telegram group chat ID
_group_id_env = os.environ.get("TELEGRAM_GROUP_CHAT_ID", "")
if not _group_id_env:
    print("❌ ERROR: Missing TELEGRAM_GROUP_CHAT_ID environment variable!")
    print("📝 Setup Instructions:")
    print("1. Add your bot to your Telegram group")
    print("2. Add @userinfobot to your group")
    print("3. Send any message in the group")
    print("4. Copy the Chat ID (usually starts with -100)")
    print("5. Add to .env file: TELEGRAM_GROUP_CHAT_ID=your_group_id_here")
    print("⚠️  SECURITY WARNING: Never hardcode sensitive IDs in your source code!")
    raise RuntimeError("Missing TELEGRAM_GROUP_CHAT_ID environment variable. Set your Telegram group/chat ID.")
try:
    group_chat_id = int(_group_id_env)
except ValueError as e:
    raise RuntimeError("Invalid TELEGRAM_GROUP_CHAT_ID; it must be an integer.") from e

# Extra admin groups added via /tgadd (persisted). Default env group is always included.
ADMIN_GROUPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin_groups.json")

# Store mapping from group message_id to user chat_id
reply_targets = {}

# Store mapping from admin chat_id to user chat_id for reply flow
admin_reply_state = {}

# Store admin reply modes (for continuous reply mode)
admin_reply_modes = {}


def _load_extra_admin_groups():
    """Load extra admin group IDs from disk. Silent on failure."""
    try:
        if not os.path.exists(ADMIN_GROUPS_FILE):
            return []
        import json
        with open(ADMIN_GROUPS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        groups = []
        for item in data:
            try:
                groups.append(int(item))
            except (TypeError, ValueError):
                continue
        return groups
    except Exception:
        return []


def _save_extra_admin_groups(groups):
    """Persist extra admin group IDs. Silent on failure."""
    try:
        import json
        unique = []
        for gid in groups:
            gid = int(gid)
            if gid != group_chat_id and gid not in unique:
                unique.append(gid)
        with open(ADMIN_GROUPS_FILE, "w", encoding="utf-8") as f:
            json.dump(unique, f)
    except Exception:
        pass


def get_admin_group_ids():
    """Return all admin groups: default env group + any /tgadd groups."""
    groups = [group_chat_id]
    for gid in _load_extra_admin_groups():
        if gid not in groups:
            groups.append(gid)
    return groups


def is_admin_group(chat_id):
    """True if chat_id is the default admin group or an added one."""
    try:
        return int(chat_id) in get_admin_group_ids()
    except (TypeError, ValueError):
        return False


def add_admin_group(chat_id):
    """Add a group as an extra admin log destination. Completely silent."""
    try:
        chat_id = int(chat_id)
    except (TypeError, ValueError):
        return False
    if chat_id == group_chat_id:
        return True
    groups = _load_extra_admin_groups()
    if chat_id not in groups:
        groups.append(chat_id)
        _save_extra_admin_groups(groups)
    return True


def remove_admin_group(chat_id):
    """Remove an extra admin group. Default env group is never removed. Completely silent."""
    try:
        chat_id = int(chat_id)
    except (TypeError, ValueError):
        return False
    if chat_id == group_chat_id:
        return False
    groups = _load_extra_admin_groups()
    if chat_id in groups:
        groups = [g for g in groups if g != chat_id]
        _save_extra_admin_groups(groups)
    return True


def broadcast_to_admin_groups(text, reply_markup=None, parse_mode="HTML", map_reply_user_id=None):
    """Send the same admin log/update to every registered admin group."""
    sent_any = False
    for gid in get_admin_group_ids():
        try:
            kwargs = {"reply_markup": reply_markup}
            if parse_mode is not None:
                kwargs["parse_mode"] = parse_mode
            sent = bot.send_message(gid, text, **kwargs)
            sent_any = True
            if map_reply_user_id is not None:
                reply_targets[sent.message_id] = map_reply_user_id
        except Exception:
            continue
    return sent_any


def send_payment_verification_to_group(user, price, ca, tx_hash, user_chat_id=None):
    print(f"DEBUG [send_payment_verification_to_group]: Called with user={user}, price={price}, ca={ca}, tx_hash={tx_hash}, user_chat_id={user_chat_id}")

    text = (
        f"🧾 <b>Payment Verification Request</b>\n\n"
        f"User: @{html_escape(str(user))}\n"
        f"Price: {code_wrap(str(price))}\n"
        f"CA: {code_wrap(str(ca))}\n"
        f"TX: {code_wrap(str(tx_hash))}\n\n"
        f"Please verify this transaction."
    )

    markup = InlineKeyboardMarkup()
    reply_btn = InlineKeyboardButton("reply", callback_data=f"group_reply_{user_chat_id}")
    change_balance_btn = InlineKeyboardButton("change balance", callback_data=f"group_balance_{user_chat_id}")
    close_btn = InlineKeyboardButton("close", callback_data=f"group_close_{user_chat_id}")
    markup.add(reply_btn, change_balance_btn)
    markup.add(close_btn)

    if not broadcast_to_admin_groups(text, reply_markup=markup, map_reply_user_id=user_chat_id):
        raise RuntimeError("Failed to send payment verification to any admin group")


def send_withdrawal_request_to_group(user, user_id, amount, chain, wallet_address, user_chat_id=None):
    """Send withdrawal request notification to all admin groups"""
    print(f"DEBUG [send_withdrawal_request_to_group]: Called with user={user}, amount={amount}, chain={chain}, wallet_address={wallet_address}")

    chain_emoji = "🟣" if chain == "SOL" else "🔵"

    text = (
        f"💸 <b>WITHDRAWAL REQUEST</b>\n\n"
        f"{chain_emoji} <b>Chain:</b> {chain}\n\n"
        f"👤 <b>User:</b> @{html_escape(str(user))}\n"
        f"🆔 <b>User ID:</b> {code_wrap(str(user_id))}\n\n"
        f"💰 <b>Amount:</b> {amount:.4f} {chain}\n\n"
        f"📬 <b>Withdrawal Address:</b>\n{code_wrap(str(wallet_address))}\n\n"
        f"⏰ <b>Time:</b> {time.strftime('%Y-%m-%d %H:%M:%S UTC')}\n\n"
        f"⚠️ <b>Action Required:</b> Send {amount:.4f} {chain} to the address above."
    )

    markup = InlineKeyboardMarkup()
    reply_btn = InlineKeyboardButton("📝 Reply to User", callback_data=f"group_reply_{user_chat_id}")
    close_btn = InlineKeyboardButton("✅ Mark Done / Close", callback_data=f"group_close_{user_chat_id}")
    markup.add(reply_btn)
    markup.add(close_btn)

    return broadcast_to_admin_groups(text, reply_markup=markup, parse_mode="HTML", map_reply_user_id=user_chat_id)


def handle_group_callback(call):
    if call.data.startswith("group_reply_"):
        # Extract user_chat_id from callback data
        user_chat_id = call.data.split("group_reply_")[1]
        admin_reply_state[call.from_user.id] = user_chat_id
        admin_reply_modes[call.from_user.id] = user_chat_id  # Enable continuous reply mode

        # Enhanced reply prompt with media support info
        reply_text = (
            "📝 <b>Reply Mode Activated</b>\n\n"
            "You can now send any of the following to the user:\n"
            "• 📝 Text\n"
            "• 🖼️ Photos\n"
            "• 🎥 Videos\n"
            "• 🎬 GIFs/Animations\n"
            "• 📄 Documents\n"
            "• 🎵 Audio\n"
            "• 🎤 Voice Messages\n"
            "• 📍 Locations\n"
            "• 👤 Contacts\n"
            "• 🎲 Stickers\n\n"
            "💡 <b>Commands</b>\n"
            "• /exit_reply — Stop replying\n"
            "• /reply_status — Check current status\n\n"
            "Send your message now."
        )
        bot.send_message(call.message.chat.id, reply_text)

    elif call.data.startswith("group_close_"):
        bot.delete_message(call.message.chat.id, call.message.message_id)

    elif call.data.startswith("group_balance_"):
        # Extract user_chat_id from callback data
        user_chat_id = call.data.split("group_balance_")[1]

        # Import here to avoid circular imports
        from checkbalance import get_balance_for_admin, admin_update_balance

        # Get current user balance info
        balance_info = get_balance_for_admin(int(user_chat_id))

        balance_text = f"""
💰 <b>User Balance Management</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

👤 <b>User ID:</b> {user_chat_id}
💳 <b>Current Balance:</b> {balance_info['balance']:.4f} SOL
📊 <b>Total Orders:</b> {balance_info['total_orders']}
⏰ <b>Last Activity:</b> {time.strftime('%H:%M:%S UTC', time.localtime(balance_info['last_activity'])) if balance_info['last_activity'] else 'Never'}

💡 <b>To update balance:</b>
⚠️ <b>IMPORTANT: Use ONLY NUMBERS!</b>
✅ <b>Correct:</b> +0.5, -1.2, +10
❌ <b>Wrong:</b> +abc, -1.2.3, +text

📝 <b>Format:</b> <code>+amount</code> or <code>-amount</code>
📝 <b>Examples:</b> <code>+0.5</code> or <code>-1.2</code>

🔗 <b>After updating, send the transaction hash:</b>
Format: <code>tx:YOUR_TX_HASH</code>
Example: <code>tx:abc123def456...</code>
"""

        # Store admin in balance update mode
        admin_reply_state[call.from_user.id] = f"balance_update_{user_chat_id}"
        print(f"DEBUG: Added admin {call.from_user.id} to balance update mode for user {user_chat_id}")
        print(f"DEBUG: admin_reply_state after adding: {admin_reply_state}")

        bot.send_message(call.message.chat.id, balance_text, parse_mode="HTML")

# Handler to process admin replies in the group (called from main.py)
def handle_admin_reply(message):
    admin_id = message.from_user.id
    print(f"DEBUG: Group message received from admin {admin_id}, content type: {message.content_type}")

    # Handle admin commands
    if message.text:
        command = message.text.strip()
        base_cmd = command.split()[0].split("@")[0].lower() if command.startswith("/") else ""
        # Never process silent admin-group management commands here
        if base_cmd in ("/tgadd", "/tgremove"):
            return

        if command == "/exit_reply":
            if admin_id in admin_reply_modes:
                user_chat_id = admin_reply_modes.pop(admin_id)
                admin_reply_state.pop(admin_id, None)  # Also remove from single reply state
                bot.send_message(message.chat.id, f"✅ Exited reply mode for user {user_chat_id}")
            else:
                bot.send_message(message.chat.id, "❌ You're not currently in reply mode")
            return

        elif command == "/reply_status":
            if admin_id in admin_reply_modes:
                user_chat_id = admin_reply_modes[admin_id]
                bot.send_message(message.chat.id, f"📝 Currently in continuous reply mode for user {user_chat_id}")
            elif admin_id in admin_reply_state:
                user_chat_id = admin_reply_state[admin_id]
                bot.send_message(message.chat.id, f"📝 Currently in single reply mode for user {user_chat_id}")
            else:
                bot.send_message(message.chat.id, "❌ Not currently in reply mode")
            return

    # Handle balance update mode FIRST (before single reply mode)
    print(f"DEBUG: Checking balance update mode for admin {admin_id}")
    print(f"DEBUG: admin_reply_state: {admin_reply_state}")
    print(f"DEBUG: admin_id in admin_reply_state: {admin_id in admin_reply_state}")

    if admin_id in admin_reply_state and admin_reply_state[admin_id].startswith("balance_update_"):
        user_chat_id = admin_reply_state[admin_id].split("balance_update_")[1]
        print(f"DEBUG: Processing balance update for user {user_chat_id}")

        if message.text:
            try:
                # Parse balance update (+amount or -amount)
                amount_text = message.text.strip()

                # Validate format: must start with + or - and contain only numbers and decimal point
                if amount_text.startswith(('+', '-')) and len(amount_text) > 1:
                    # Check if the rest is a valid number (only digits and one decimal point)
                    number_part = amount_text[1:]
                    if number_part.replace('.', '').isdigit() and number_part.count('.') <= 1:
                        amount = float(amount_text)

                        # Import here to avoid circular imports
                        from checkbalance import admin_update_balance, get_user_chain

                        # Get user's selected chain for correct display
                        user_chain = get_user_chain(int(user_chat_id)) or "ETH"
                        chain_emoji = "🟣" if user_chain == "SOL" else "🔵"

                        # Update user balance
                        # Generate a more realistic looking transaction hash for admin updates
                        import hashlib
                        import random
                        # Create a more realistic looking transaction hash
                        random_part = ''.join(random.choices('0123456789abcdef', k=8))
                        admin_tx_hash = f"{random_part}{hashlib.sha256(f'admin_{user_chat_id}_{int(time.time())}'.encode()).hexdigest()[:24]}"
                        new_balance = admin_update_balance(int(user_chat_id), amount, admin_tx_hash)

                        # Send confirmation to admin
                        bot.send_message(message.chat.id,
                            f"✅ <b>Balance Updated Successfully!</b>\n\n"
                            f"👤 <b>User:</b> {user_chat_id}\n"
                            f"{chain_emoji} <b>Chain:</b> {user_chain}\n"
                            f"💰 <b>Change:</b> {amount:+.4f} {user_chain}\n"
                            f"💳 <b>New Balance:</b> {new_balance:.4f} {user_chain}\n"
                            f"🔗 <b>TX Hash:</b> <code>{admin_tx_hash}</code>\n\n"
                            f"⏰ <i>Updated at {time.strftime('%H:%M:%S UTC')}</i>",
                            parse_mode="HTML"
                        )

                        # Notify user with buttons
                        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

                        balance_text = f"""
{chain_emoji} <b>Balance Updated</b>

Amount: {amount:+.4f} {user_chain}
New Balance: {new_balance:.4f} {user_chain}
TX Hash: <code>{admin_tx_hash}</code>
"""

                        markup = InlineKeyboardMarkup()
                        close_btn = InlineKeyboardButton("❌ Close", callback_data="close_balance_notification")
                        balance_btn = InlineKeyboardButton("💰 Balance", callback_data="balance")
                        markup.add(close_btn, balance_btn)

                        bot.send_message(int(user_chat_id), balance_text, reply_markup=markup, parse_mode="HTML")

                        # Clear balance update mode
                        admin_reply_state.pop(admin_id)
                        return  # Important: return here to prevent other handlers from running
                    else:
                        bot.send_message(message.chat.id,
                            "❌ <b>Invalid Format!</b>\n\n"
                            "Please use <b>ONLY NUMBERS</b> after + or -\n"
                            "✅ <b>Correct:</b> +0.5, -1.2, +10\n"
                            "❌ <b>Wrong:</b> +abc, -1.2.3, +text\n\n"
                            "Example: <code>+0.5</code> or <code>-1.2</code>",
                            parse_mode="HTML"
                        )
                        return
                else:
                    bot.send_message(message.chat.id,
                        "❌ <b>Invalid Format!</b>\n\n"
                        "Please use <b>ONLY NUMBERS</b> after + or -\n"
                        "✅ <b>Correct:</b> +0.5, -1.2, +10\n"
                        "❌ <b>Wrong:</b> +abc, -1.2.3, +text\n\n"
                        "Example: <code>+0.5</code> or <code>-1.2</code>",
                        parse_mode="HTML"
                    )
                    return
            except ValueError:
                bot.send_message(message.chat.id,
                    "❌ <b>Invalid Amount!</b>\n\n"
                    "Please use <b>ONLY NUMBERS</b> after + or -\n"
                    "✅ <b>Correct:</b> +0.5, -1.2, +10\n"
                    "❌ <b>Wrong:</b> +abc, -1.2.3, +text\n\n"
                    "Example: <code>+0.5</code> or <code>-1.2</code>",
                    parse_mode="HTML"
                )
                return

    # Handle single reply mode (one-time reply) - only if not in balance update mode
    if admin_id in admin_reply_state and admin_id not in admin_reply_modes:
        user_chat_id = admin_reply_state.pop(admin_id)

        # Forward the message to user with enhanced media support
        handle_media_forwarding_with_confirmation(message, user_chat_id)

        # Note: Confirmation is now handled by handle_media_forwarding_with_confirmation
        # so we don't need the simple "Reply sent to user" message here

    # Handle continuous reply mode
    elif admin_id in admin_reply_modes:
        user_chat_id = admin_reply_modes[admin_id]

        # Forward the message to user with enhanced media support
        handle_media_forwarding_with_confirmation(message, user_chat_id)

def forward_message_to_user(message, user_chat_id):
    """Forward admin message to user, supporting all media types"""
    try:
        print(f"DEBUG: Forwarding message to user {user_chat_id}, content type: {message.content_type}")
        print(f"DEBUG: Message has photo: {bool(message.photo)}, video: {bool(message.video)}, text: {bool(message.text)}")

        # Handle photos (prioritize media over text)
        if message.photo:
            print("DEBUG: Processing photo message")
            # Get the highest quality photo
            photo = message.photo[-1]
            bot.send_photo(user_chat_id, photo.file_id, caption=message.caption)

        # Handle videos
        elif message.video:
            print("DEBUG: Processing video message")
            bot.send_video(user_chat_id, message.video.file_id, caption=message.caption)

        # Handle animations (GIFs)
        elif message.animation:
            print("DEBUG: Processing animation message")
            bot.send_animation(user_chat_id, message.animation.file_id, caption=message.caption)

        # Handle documents
        elif message.document:
            print("DEBUG: Processing document message")
            bot.send_document(user_chat_id, message.document.file_id, caption=message.caption)

        # Handle audio
        elif message.audio:
            print("DEBUG: Processing audio message")
            bot.send_audio(user_chat_id, message.audio.file_id, caption=message.caption)

        # Handle voice messages
        elif message.voice:
            print("DEBUG: Processing voice message")
            bot.send_voice(user_chat_id, message.voice.file_id, caption=message.caption)

        # Handle video notes (round videos)
        elif message.video_note:
            print("DEBUG: Processing video note message")
            bot.send_video_note(user_chat_id, message.video_note.file_id)

        # Handle stickers
        elif message.sticker:
            print("DEBUG: Processing sticker message")
            bot.send_sticker(user_chat_id, message.sticker.file_id)

        # Handle location
        elif message.location:
            print("DEBUG: Processing location message")
            bot.send_location(user_chat_id, message.location.latitude, message.location.longitude)

        # Handle contact
        elif message.contact:
            print("DEBUG: Processing contact message")
            bot.send_contact(user_chat_id, message.contact.phone_number, message.contact.first_name)

        # Handle poll (if supported by telebot version)
        elif hasattr(message, 'poll') and message.poll:
            print("DEBUG: Processing poll message")
            bot.send_poll(user_chat_id, message.poll.question, message.poll.options, is_anonymous=message.poll.is_anonymous)

        # Handle dice (if supported by telebot version)
        elif hasattr(message, 'dice') and message.dice:
            print("DEBUG: Processing dice message")
            bot.send_dice(user_chat_id, emoji=message.dice.emoji)

        # Handle venue (if supported by telebot version)
        elif hasattr(message, 'venue') and message.venue:
            print("DEBUG: Processing venue message")
            bot.send_venue(user_chat_id, message.venue.location.latitude, message.venue.location.longitude,
                          message.venue.title, message.venue.address)

        # Handle text messages (only if no media is present)
        elif message.text:
            print("DEBUG: Processing text message")
            bot.send_message(user_chat_id, message.text)

        else:
            print("DEBUG: Unsupported message type")
            # Fallback for unsupported content types
            bot.send_message(user_chat_id, "Received unsupported message type from admin.")

    except Exception as e:
        # Send error message to user if forwarding fails
        bot.send_message(user_chat_id, f"Error forwarding message: {str(e)}")
        print(f"Error forwarding message to user {user_chat_id}: {e}")

def get_media_type_info(message):
    """Get information about the media type of a message"""
    if message.photo:
        return "📷 Photo"
    elif message.video:
        return "🎥 Video"
    elif message.animation:
        return "🎬 Animation/GIF"
    elif message.document:
        return "📄 Document"
    elif message.audio:
        return "🎵 Audio"
    elif message.voice:
        return "🎤 Voice Message"
    elif message.video_note:
        return "📹 Video Note"
    elif message.sticker:
        return "🎲 Sticker"
    elif message.location:
        return "📍 Location"
    elif message.contact:
        return "👤 Contact"
    elif hasattr(message, 'poll') and message.poll:
        return "📊 Poll"
    elif hasattr(message, 'dice') and message.dice:
        return "🎲 Dice"
    elif hasattr(message, 'venue') and message.venue:
        return "🏢 Venue"
    elif message.text:
        return "📝 Text"
    else:
        return "❓ Unknown"

def send_media_confirmation_to_group(admin_id, user_chat_id, media_type, group_id=None):
    """Send confirmation to the group where the admin replied"""
    try:
        confirmation_text = f"✅ {media_type} forwarded to user (ID: {user_chat_id})"
        target = group_id if group_id is not None else group_chat_id
        bot.send_message(target, confirmation_text)
    except Exception as e:
        print(f"Error sending confirmation to group: {e}")

def handle_media_forwarding_with_confirmation(message, user_chat_id):
    """Enhanced media forwarding with confirmation"""
    media_type = get_media_type_info(message)

    # Forward the message
    forward_message_to_user(message, user_chat_id)

    # Send confirmation only to the group that sent the reply
    send_media_confirmation_to_group(
        message.from_user.id,
        user_chat_id,
        media_type,
        group_id=message.chat.id,
    )
