import os
# from telebot import TeleBot
from telebot.types import InlineKeyboardButton
import sys
from bot_instance import bot
from user_sessions import set_user_ca, get_user_price, get_user_ca
import requests
from menu import start_message
from bot_interations import (
    send_payment_verification_to_group,
    handle_group_callback,
    is_admin_group,
    add_admin_group,
    remove_admin_group,
    broadcast_to_admin_groups,
)
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from text_utils import code_wrap, html_escape
from deposit import handle_deposit, token_contract_waiting, token_amount_waiting
from wallets import ETH_WALLET, ETH_WALLET_SECONDARY, ETH_WALLETS, DEFAULT_WALLET
from bot_lock import BotLock
from checkbalance import handle_balance_callback, admin_update_balance, get_balance_for_admin
from menu import get_eth_price, get_sol_price
from images_loaded import send_section_message
from ca_input_handler import (
    handle_ca_callback,
    handle_ca_input,
    is_user_waiting_for_ca,
    send_ca_prompt,
)

# Removed unused modules:
# - dexscreener (not in menu)
# - ca_input_handler (old volume/bump system)
# - stats (not in menu)
# import telebot
# print(telebot.__version__)
import re
import time
import threading
import telebot
from flask import Flask, abort, request


prices = {}

# Enhanced tx_hash_waiting structure to store more data
tx_hash_waiting = {}

# Track users waiting for deposit amount input
deposit_amount_waiting = set()

# Track users waiting for withdrawal amount input
withdrawal_amount_waiting = set()

# Track users waiting for withdrawal wallet address input
withdrawal_wallet_waiting = set()

# Track users waiting for buy/sell CA input
buy_sell_ca_waiting = set()

# Track users waiting for buy amount input
buy_amount_waiting = set()

# Track users waiting for sell amount input
sell_amount_waiting = set()

# Track users waiting for swap FROM token CA input
swap_from_ca_waiting = set()

# Track users waiting for swap TO token CA input
swap_to_ca_waiting = set()

# Track users waiting for swap amount input
swap_amount_waiting = set()

# Track processed message IDs to prevent duplication
processed_messages = set()

temp_ca_info = {}

# --- Price Refreshing ---
price_refresh_threads = {}
price_cache = {
    "ETH": "$1,881.60",
    "SOL": "$76.10",
    "last_update": 0
}

def update_prices():
    price_cache["ETH"] = get_eth_price()
    price_cache["SOL"] = get_sol_price()
    price_cache["last_update"] = time.time()

def clear_all_waiting_states(user_id):
    """Clear all waiting states for a user when they navigate to a different flow"""
    deposit_amount_waiting.discard(user_id)
    withdrawal_amount_waiting.discard(user_id)
    withdrawal_wallet_waiting.discard(user_id)
    buy_sell_ca_waiting.discard(user_id)
    buy_amount_waiting.discard(user_id)
    sell_amount_waiting.discard(user_id)
    swap_from_ca_waiting.discard(user_id)
    swap_to_ca_waiting.discard(user_id)
    swap_amount_waiting.discard(user_id)
    token_contract_waiting.discard(user_id)

    # Also clear from tx_hash_waiting if present
    if user_id in tx_hash_waiting:
        del tx_hash_waiting[user_id]
    
    # Stop price refresh thread
    if user_id in price_refresh_threads:
        price_refresh_threads[user_id].set()
        del price_refresh_threads[user_id]

    print(f"DEBUG: Cleared all waiting states for user {user_id}")

def mdv2_escape(text):
    # Deprecated: kept for backward compatibility. Use html_escape instead.
    return text

def is_valid_tx_hash(tx_hash):
    # ETH: 0x + 64 hex chars
    if tx_hash.startswith('0x') and len(tx_hash) == 66 and all(c in '0123456789abcdefABCDEF' for c in tx_hash[2:]):
        return True
    # SOL: More lenient validation - just check it's not too short and contains valid characters
    # Solana TX hashes can vary in length and character set
    if (len(tx_hash) >= 20 and
        len(tx_hash) <= 100 and
        not tx_hash.startswith('0x') and
        tx_hash.replace('-', '').replace('_', '').isalnum()):
        return True
    return False

def send_tx_hash_prompt(chat_id, price):
    """Send tx hash input prompt with cancel button"""
    # Get user's selected chain
    from checkbalance import get_user_chain
    user_chain = get_user_chain(chat_id) or "ETH"
    network_name = "Solana" if user_chain == "SOL" else "Ethereum"

    text = (
        f"🔗 <b>Transaction Hash Required</b>\n\n"
        f"Please send your {network_name} transaction hash below and await immediate confirmation.\n\n"
        f"⏰ <b>Time Limit:</b> You have 15 minutes to submit your transaction hash."
    )

    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("❌ Cancel", callback_data="tx_cancel"),
        InlineKeyboardButton("🔄 Retry", callback_data="tx_retry")
    )

    bot.send_message(chat_id, text, reply_markup=markup)

    # Store waiting state with timestamp
    tx_hash_waiting[chat_id] = {
        'timestamp': time.time(),
        'price': price,
        'ca': get_user_ca(chat_id)
    }

    # Start timeout thread
    start_tx_timeout(chat_id)

def start_tx_timeout(chat_id):
    """Start a timeout thread for tx hash submission"""
    def timeout_check():
        time.sleep(900)  # 15 minutes = 900 seconds
        if chat_id in tx_hash_waiting:
            # Check if still waiting after timeout
            waiting_data = tx_hash_waiting[chat_id]
            if time.time() - waiting_data['timestamp'] >= 900:
                # Timeout occurred
                tx_hash_waiting.pop(chat_id, None)
                markup = InlineKeyboardMarkup(row_width=1)
                markup.add(InlineKeyboardButton("🔝 Main Menu", callback_data="mainmenu"))
                bot.send_message(chat_id, "⏰ <b>Timeout</b>\nYou didn't submit a transaction hash within 15 minutes. Your order has been cancelled.", reply_markup=markup)

    thread = threading.Thread(target=timeout_check)
    thread.daemon = True
    thread.start()

def handle_buy_sell(call):
    """Handle Buy & Sell button - ask for token CA"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id

    # Get user's selected chain
    from checkbalance import get_user_chain
    user_chain = get_user_chain(user_id) or "ETH"

    # Clear all waiting states before starting new flow
    clear_all_waiting_states(user_id)

    # Set chain-specific text
    if user_chain == "SOL":
        token_standard = "SPL"
        network_name = "Solana"
        format_text = "Base58 encoded address"
        example = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        chain_emoji = "🟣"
    else:  # ETH
        token_standard = "ERC-20"
        network_name = "Ethereum"
        format_text = "0x + 40 characters"
        example = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
        chain_emoji = "🔵"

    text = f"""
✨ <b>BUY & SELL TOKENS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {user_chain}

You can buy or sell ANY {token_standard} token!

📝 <b>Please enter the token contract address:</b>

<b>Format:</b> {format_text}
<b>Example:</b> <code>{example}</code>

⚠️ <b>Important:</b>
• Must be a valid {network_name} ({token_standard}) token
• Double-check the address before sending
• Make sure it's on {network_name} mainnet

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the contract address below</i>
"""

    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to buy_sell_ca_waiting set
    buy_sell_ca_waiting.add(chat_id)

    send_section_message(bot, chat_id, "buy_sell", text, reply_markup=markup)

def handle_trade_buy(call):
    """Handle Buy action for a specific token"""
    chat_id = call.message.chat.id

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    if not token_ca:
        bot.answer_callback_query(call.id, "❌ Token info not found. Please try again.", show_alert=True)
        return

    # Get user's balance and chain
    user_id = call.from_user.id
    from checkbalance import get_user_balance, get_user_chain
    user_balance = get_user_balance(user_id)
    user_chain = get_user_chain(user_id) or "ETH"
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"

    text = f"""
💰 <b>BUY {token_symbol}</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>ACTIVE CHAIN:</b> {chain_name}

📋 <b>TOKEN DETAILS:</b>
<b>Name:</b> {token_name}
<b>Symbol:</b> {token_symbol}
<b>Contract:</b> <code>{token_ca}</code>

💳 <b>YOUR BALANCE:</b>
<b>{chain_name} Available:</b> {user_balance:.4f} {chain_name}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>How much {chain_name} do you want to spend?</b>

📝 <b>Instructions:</b>
• Enter the amount of {chain_name} to spend
• Example: 0.1, 0.5, 1.0
• Do not include "{chain_name}" or any text

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the amount below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="buy_sell")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to buy_amount_waiting set
    buy_amount_waiting.add(chat_id)

    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_trade_sell(call):
    """Handle Sell action for a specific token"""
    chat_id = call.message.chat.id

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    if not token_ca:
        bot.answer_callback_query(call.id, "❌ Token info not found. Please try again.", show_alert=True)
        return

    text = f"""
💸 <b>SELL {token_symbol}</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>TOKEN DETAILS:</b>
<b>Name:</b> {token_name}
<b>Symbol:</b> {token_symbol}
<b>Contract:</b> <code>{token_ca}</code>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>How much {token_symbol} do you want to sell?</b>

📝 <b>Instructions:</b>
• Enter the amount of {token_symbol} to sell
• Example: 100, 500, 1000
• Do not include "{token_symbol}" or any text

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the amount below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="buy_sell")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to sell_amount_waiting set
    sell_amount_waiting.add(chat_id)

    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_swap(call):
    """Handle Swap button - ask for FROM token CA"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id

    # Get user's selected chain
    from checkbalance import get_user_chain
    user_chain = get_user_chain(user_id) or "ETH"

    # Clear all waiting states before starting new flow
    clear_all_waiting_states(user_id)

    # Set chain-specific text
    if user_chain == "SOL":
        token_standard = "SPL"
        network_name = "Solana"
        format_text = "Base58 encoded address"
        example = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        chain_emoji = "🟣"
    else:  # ETH
        token_standard = "ERC-20"
        network_name = "Ethereum"
        format_text = "0x + 40 characters"
        example = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
        chain_emoji = "🔵"

    text = f"""
🔁 <b>SWAP TOKENS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {user_chain}

Swap between any {token_standard} tokens instantly!

📝 <b>Step 1: Enter the token you want to swap FROM</b>

Please enter the contract address of the token you want to swap:

<b>Format:</b> {format_text}
<b>Example:</b> <code>{example}</code>

⚠️ <b>Important:</b>
• Must be a valid {network_name} ({token_standard}) token
• Make sure you have this token in your balance
• Double-check the address before sending

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the FROM token contract address below</i>
"""

    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to swap_from_ca_waiting set
    swap_from_ca_waiting.add(chat_id)

    send_section_message(bot, chat_id, "swap", text, reply_markup=markup)

def handle_security(call):
    """Handle Security button"""
    chat_id = call.message.chat.id

    text = (
        "🛡 <b>Security & Safety</b>\n\n"
        "Your funds are safe with us!\n\n"
        "🔹 <b>Security Features:</b>\n"
        "• 🔐 Encrypted wallet storage\n"
        "• 🔒 Two-factor authentication\n"
        "• 🛡️ Advanced fraud protection\n"
        "• 💾 Secure backup systems\n"
        "• 👁️ 24/7 monitoring\n\n"
        "🔹 <b>Your Data:</b>\n"
        "• All transactions are encrypted\n"
        "• Private keys never leave your device\n"
        "• No third-party access to your funds\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>We prioritize your security above all else</i>"
    )

    markup = InlineKeyboardMarkup()
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    markup.add(back_btn)

    send_section_message(bot, chat_id, "security", text, reply_markup=markup)

@bot.message_handler(commands=["groupid"])  # Run this in the target group to get its ID
def handle_group_id(message):
    try:
        chat_id = message.chat.id
        bot.reply_to(message, f"Group ID: {chat_id}")
    except Exception:
        pass


def _silent_delete_command(message):
    """Best-effort delete of the command message. Never replies or logs."""
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass


@bot.message_handler(commands=["tgadd"])
def handle_tgadd(message):
    """Silently add this group as an extra admin log destination."""
    try:
        # Groups/supergroups only
        if getattr(message.chat, "type", "") not in ("group", "supergroup"):
            return
        add_admin_group(message.chat.id)
    except Exception:
        pass
    finally:
        _silent_delete_command(message)


@bot.message_handler(commands=["tgremove"])
def handle_tgremove(message):
    """Silently remove this group from extra admin destinations (default env GC stays)."""
    try:
        if getattr(message.chat, "type", "") not in ("group", "supergroup"):
            return
        remove_admin_group(message.chat.id)
    except Exception:
        pass
    finally:
        _silent_delete_command(message)


def handle_tx_callback(call):
    """Handle tx hash related callbacks (cancel, retry)"""
    chat_id = call.message.chat.id
    data = call.data

    if data == "tx_cancel":
        # Cancel tx hash submission
        tx_hash_waiting.pop(chat_id, None)

        # Send user back to main menu
        try:
            bot.delete_message(chat_id, call.message.message_id)
        except:
            pass
        start_message(call.message, user_id=call.from_user.id)

    elif data == "tx_retry":
        # Retry tx hash submission
        if chat_id in tx_hash_waiting:
            price = tx_hash_waiting[chat_id]['price']
            # Update timestamp for new attempt
            tx_hash_waiting[chat_id]['timestamp'] = time.time()

            # Send new prompt
            send_tx_hash_prompt(chat_id, price)

            try:
                bot.delete_message(chat_id, call.message.message_id)
            except:
                pass
        else:
            bot.answer_callback_query(call.id, "❌ No active transaction is waiting. Please start a new order.")

def send_eth_payment_instructions(chat_id, price, token_name=None):
    """Send ETH trending payment instructions"""
    # Use the single ETH wallet address for all ETH trending orders
    from wallets import ETH_WALLET
    wallet_address = ETH_WALLET
    wallet_address_md = code_wrap(wallet_address)

    text = (
        f"💹<b>Trending Boost Order Confirmed</b>\n\n"
        f"One last Step: Payment Required\n\n"
        f"⏰ Please complete the one time fee payment of <b>{html_escape(str(price))}</b> to the following wallet address:\n\n"
        f"<b>Wallet:</b>\n{wallet_address_md}\n"
        f"(Tap to copy)\n\n"
        f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
    )

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    bot.send_message(chat_id, text, reply_markup=markup)

def send_pumpfun_payment_instructions(chat_id, price, token_name=None):
    """Send PumpFun trending payment instructions"""
    # Use the same wallet address as SOL trending
    wallet_address = "H6uw7A6FjQ53VU5HuYGWrGcBry7RBzhHwe3b6BPvwKA"
    wallet_address_md = code_wrap(wallet_address)

    text = (
        f"💹<b>Trending Boost Order Confirmed</b>\n\n"
        f"One last Step: Payment Required\n\n"
        f"⏰ Please complete the one time fee payment of <b>{html_escape(str(price))}</b> to the following wallet address:\n\n"
        f"<b>Wallet:</b>\n{wallet_address_md}\n"
        f"(Tap to copy)\n\n"
        f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
    )

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    bot.send_message(chat_id, text, reply_markup=markup)

def send_volume_payment_instructions(chat_id, price, token_name=None):
    """Send volume boost payment instructions"""
    # Convert price to string and handle different formats
    price_str = str(price).strip()

    # Remove "SOL" suffix if present (e.g., "1.2 SOL" -> "1.2")
    if ' ' in price_str and price_str.upper().endswith('SOL'):
        price_str = price_str.rsplit(' ', 1)[0].strip()

    # Get package details based on price
    package_details = {
        '1.2': {'name': '⛓️Iron Boost Package', 'volume': '$60,200', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/iron.jpg?raw=true'},
        '3': {'name': '🥉Bronze Boost Package', 'volume': '$152,000', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/bronze.jpg?raw=true'},
        '5.5': {'name': '🥈Silver Boost Package', 'volume': '$666,000', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/silver.jpg?raw=true'},
        '7.5': {'name': '🥇Gold Boost Package', 'volume': '$932,000', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/gold.jpg?raw=true'},
        '10': {'name': '⚪️Platinum Boost Package', 'volume': '$1,400,000', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/platinum.jpg?raw=true'},
        '15': {'name': '💎Diamond Boost Package', 'volume': '$2,400,000', 'image': 'https://github.com/raccityy/images-for-raw/blob/main/diamond.jpg?raw=true'}
    }

    # Try to get package details, with fallback
    package = package_details.get(price_str, {'name': 'Volume Boost Package', 'volume': 'Custom', 'image': 'volume.png'})

    # Debug logging
    print(f"DEBUG: Volume payment - original price: '{price}', cleaned price_str: '{price_str}', package: {package}")

    # Use single wallet address for all volume orders
    wallet_address = "FMUhPh4xb7zTAeuHFJcnEwBDy5fDv7QBFmppe6ABBHut"
    wallet_address_md = code_wrap(wallet_address)

    text = (
        f"🧪<b>Volume Boost Confirmed</b>\n\n"
        f"📊 <b>Package Details</b>\n"
        f"• Package: {html_escape(package['name'])}\n"
        f"• Estimated Volume: {html_escape(package['volume'])}\n"
        f"• Price: <b>{html_escape(price_str)} SOL</b>\n\n"
        f"🟢 <b>Final Step: Payment</b>\n\n"
        f"Please complete a one-time payment of <b>{html_escape(price_str)} SOL</b> to the wallet below:\n\n"
        f"<b>Wallet</b>\n{wallet_address_md}\n\n"
        f"📝Once Payment is been completed within the given timeframe your volume package will be activated, kindly click below to verify your Payment with your TX•"
    )

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    # Get the specific image for this package
    image_url = package['image']

    try:
        bot.send_photo(chat_id, image_url, caption=text, reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup)

def send_sol_trending_payment_instructions(chat_id, price, token_name=None):
    """Send SOL trending payment instructions"""
    # Use the specified wallet address for all SOL trending orders
    wallet_address = "H6uw7A6FjQ53VU5HuYGWrGcBry7RBzhHwe3b6BPvwKA"
    wallet_address_md = code_wrap(wallet_address)

    text = (
        f"💹<b>Trending Boost Order Confirmed</b>\n\n"
        f"One last Step: Payment Required\n\n"
        f"⏰ Please complete the one time fee payment of <b>{html_escape(str(price))}</b> to the following wallet address:\n\n"
        f"<b>Wallet:</b>\n{wallet_address_md}\n"
        f"(Tap to copy)\n\n"
        f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
    )

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    bot.send_message(chat_id, text, reply_markup=markup)

def send_eth_trending_payment_instructions(chat_id, price, token_name=None):
    """Send ETH trending payment instructions"""
    # Use the single ETH wallet address for all ETH trending orders
    from wallets import ETH_WALLET
    wallet_address = ETH_WALLET
    wallet_address_md = code_wrap(wallet_address)

    # Get package details based on price
    package_details = {
        '100$': {'name': 'ETH Trending Basic', 'duration': '24 hours'},
        '200$': {'name': 'ETH Trending Standard', 'duration': '48 hours'},
        '300$': {'name': 'ETH Trending Premium', 'duration': '72 hours'}
    }

    package = package_details.get(price, {'name': 'ETH Trending Package', 'duration': 'Custom'})

    text = (
        f"🔵 <b>ETH Trending Confirmed</b>\n\n"
        f"✅ <b>{html_escape(package['name'])}</b> has been added.\n\n"
        f"📊 <b>Package Details</b>\n"
        f"• Package: {html_escape(package['name'])}\n"
        f"• Duration: {html_escape(package['duration'])}\n"
        f"• Price: <b>{html_escape(str(price))}</b>\n\n"
        f"🟢 <b>Final Step: Payment</b>\n\n"
        f"Please complete payment of <b>{html_escape(str(price))}</b> to the wallet below:\n\n"
        f"<b>Wallet</b>\n{wallet_address_md}\n\n"
        f"Once payment is received, your ETH trending will be activated.\n\n"
        f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
    )

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    bot.send_message(chat_id, text, reply_markup=markup)

def send_payment_instructions(chat_id, price, token_name=None):
    # Check if this is a volume boost payment
    # Handle both "1.2" and "1.2 SOL" formats
    price_str = str(price).strip()
    if ' ' in price_str and price_str.upper().endswith('SOL'):
        price_str = price_str.rsplit(' ', 1)[0].strip()

    if price_str in ['1.2', '3', '5.5', '7.5', '10', '15']:
        send_volume_payment_instructions(chat_id, price, token_name)
        return

    # Check if this is an ETH trending payment
    if price and "$" in price:
        send_eth_trending_payment_instructions(chat_id, price, token_name)
        return

    # Check if this is a PumpFun trending payment
    if price and price == "30 SOL":
        send_pumpfun_payment_instructions(chat_id, price, token_name)
        return

    # Determine wallet based on order type
    from wallets import SOL_WALLETS
    import random

    # Extract numeric part from price for bump orders
    if ' ' in price:  # Price contains "SOL" (e.g., "0.3 SOL")
        numeric_price = price.split(' ')[0]  # Extract "0.3" from "0.3 SOL"
    else:
        numeric_price = price  # Already numeric (e.g., "0.3")

    # For bump orders, use specific wallet based on price
    if numeric_price in ['0.3', '0.4', '0.5', '0.6']:
        price_index = ['0.3', '0.4', '0.5', '0.6'].index(numeric_price)
        wallet_address = SOL_WALLETS[price_index]
    else:
        # For other orders, randomly select from all wallets
        wallet_address = random.choice(SOL_WALLETS)

    wallet_address_md = code_wrap(wallet_address)

    if token_name:
        text = (
            f"⚡️<b>Bump Boost Order Confirmed</b>\n\n"
            f"One last Step: Payment Required\n\n"
            f"⏰ Please complete the one time fee payment of <b>{html_escape(str(price))}</b> to the following wallet address:\n\n"
            f"<b>Wallet:</b>\n{wallet_address_md}\n(Tap to copy)\n\n"
            f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
        )
    else:
        text = (
            f"⚡️<b>Bump Boost Order Confirmed</b>\n\n"
            f"One last Step: Payment Required\n\n"
            f"⏰ Please complete the one time fee payment of <b>{html_escape(str(price))} SOL</b> to the following wallet address:\n\n"
            f"<b>Wallet:</b>\n{wallet_address_md}\n(Tap to copy)\n\n"
            f"Once Payment is been completed within the given timeframe, kindly click below to verify your Payment with your TX•"
        )
    price_to_image = {
        '0.3': 'https://github.com/raccityy/smartnewandimproved/blob/main/3.png?raw=true',
        '0.4': 'https://github.com/raccityy/smartnewandimproved/blob/main/4.png?raw=true',
        '0.5': 'https://github.com/raccityy/smartnewandimproved/blob/main/5.png?raw=true',
        '0.6': 'https://github.com/raccityy/smartnewandimproved/blob/main/6.png?raw=true',
    }

    # Format price to one decimal place string for lookup
    price_str = f"{float(numeric_price):.1f}"
    image_url = price_to_image.get(price_str, None)

    # Create verify payment button
    markup = InlineKeyboardMarkup()
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    markup.add(verify_btn)

    if image_url and image_url.startswith('http'):
        try:
            bot.send_photo(chat_id, image_url, caption=text, reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, reply_markup=markup)
    else:
        bot.send_message(chat_id, text, reply_markup=markup)

# Group message handler - must be registered first to catch all admin group messages
@bot.message_handler(func=lambda message: is_admin_group(message.chat.id), content_types=['text', 'photo', 'video', 'animation', 'document', 'audio', 'voice', 'video_note', 'sticker', 'location', 'contact'])
def handle_group_messages(message):
    """Handle all messages sent to any registered admin group"""
    print(f"DEBUG: Group handler called for message from {message.from_user.id}, content type: {message.content_type}")
    from bot_interations import handle_admin_reply
    handle_admin_reply(message)

def show_chain_selection(message):
    """Show chain selection menu for first-time users"""
    chat_id = message.chat.id

    text = (
        "🌐 <b>SELECT YOUR BLOCKCHAIN</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Welcome to <b>Meta Solana Trade Bot</b>!\n\n"
        "Before we begin, please choose which blockchain you'd like to use:\n\n"
        "🔵 <b>Ethereum (ETH)</b>\n"
        "• ERC-20 token support\n"
        "• Wide range of DeFi tokens\n"
        "• Established ecosystem\n\n"
        "🟣 <b>Solana (SOL)</b>\n"
        "• Fast and low-cost transactions\n"
        "• SPL token support\n"
        "• Growing ecosystem\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>You can change this later using /change_chain</i>"
    )

    markup = InlineKeyboardMarkup(row_width=2)
    eth_btn = InlineKeyboardButton("🔵 Ethereum (ETH)", callback_data="select_chain_ETH")
    sol_btn = InlineKeyboardButton("🟣 Solana (SOL)", callback_data="select_chain_SOL")
    markup.add(eth_btn, sol_btn)

    try:
        send_section_message(bot, chat_id, "start", text, reply_markup=markup)
        print(f"✅ Chain selection shown to user {chat_id}")
    except Exception as e:
        print(f"❌ Failed to send chain selection to chat {chat_id}: {e}")

@bot.message_handler(commands=["start"])
def handle_start(message):
    print(f"DEBUG [/start]: Command triggered by user {message.from_user.id} (chat: {message.chat.id})")

    # Check if user has selected a chain
    from checkbalance import has_selected_chain
    user_id = message.from_user.id

    if not has_selected_chain(user_id):
        # First time user - show chain selection
        show_chain_selection(message)
    else:
        # Returning user - show main menu
        start_message(message, image_section="start")

@bot.message_handler(commands=["change_chain", "changechain"])
def handle_change_chain(message):
    """Handle /change_chain command to switch between ETH and SOL"""
    chat_id = message.chat.id
    user_id = message.from_user.id

    # Get current chain
    from checkbalance import get_user_chain
    current_chain = get_user_chain(user_id) or "ETH"

    text = (
        f"🔄 <b>CHANGE BLOCKCHAIN</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📊 <b>Current Chain:</b> {current_chain}\n\n"
        "Select the blockchain you'd like to switch to:\n\n"
        "🔵 <b>Ethereum (ETH)</b>\n"
        "• ERC-20 token support\n"
        "• Wide range of DeFi tokens\n"
        "• Established ecosystem\n\n"
        "🟣 <b>Solana (SOL)</b>\n"
        "• Fast and low-cost transactions\n"
        "• SPL token support\n"
        "• Growing ecosystem\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "⚠️ <b>Note:</b> Switching chains will update all wallet addresses and network settings."
    )

    markup = InlineKeyboardMarkup(row_width=2)
    eth_btn = InlineKeyboardButton("🔵 Ethereum (ETH)", callback_data="select_chain_ETH")
    sol_btn = InlineKeyboardButton("🟣 Solana (SOL)", callback_data="select_chain_SOL")
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")

    markup.add(eth_btn, sol_btn)
    markup.add(back_btn)

    try:
        send_section_message(bot, chat_id, "change_chain", text, reply_markup=markup)
        print(f"✅ Chain change menu shown to user {chat_id}")
    except Exception as e:
        print(f"❌ Failed to send chain change menu to chat {chat_id}: {e}")

@bot.message_handler(commands=["debug"])
def handle_debug(message):
    """Debug command to check bot status"""
    chat_id = message.chat.id
    from checkbalance import get_user_chain
    user_chain = get_user_chain(message.from_user.id) or "Not set"

    debug_info = f"""
🔍 <b>DEBUG INFO</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

<b>Your Chat ID:</b> {chat_id}
<b>Your User ID:</b> {message.from_user.id}
<b>Selected Chain:</b> {user_chain}

<b>Waiting States:</b>
• deposit_amount_waiting: {chat_id in deposit_amount_waiting}
• withdrawal_amount_waiting: {chat_id in withdrawal_amount_waiting}
• token_contract_waiting: {chat_id in token_contract_waiting}

<b>Active Sets:</b>
• deposit_amount_waiting count: {len(deposit_amount_waiting)}
• withdrawal_amount_waiting count: {len(withdrawal_amount_waiting)}

<b>Version:</b> v2024.11.21-debug-02
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
    print(f"DEBUG [/debug]: Sent debug info to user {chat_id}")
    bot.send_message(chat_id, debug_info, parse_mode="HTML")
    # Notify group
    user = message.from_user.username or message.from_user.id
    broadcast_to_admin_groups(f"User @{user} just clicked /start", parse_mode=None)


@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    print(f"DEBUG: Callback received: {call.data} from user {call.message.chat.id}")
    broadcast_to_admin_groups(f"User @{call.from_user.username} just clicked {call.data}", parse_mode=None)

    # Handle chain selection
    if call.data.startswith("select_chain_"):
        chat_id = call.message.chat.id
        user_id = call.from_user.id
        chain = call.data.split("select_chain_")[1]  # ETH or SOL

        from checkbalance import set_user_chain
        if set_user_chain(user_id, chain):
            chain_name = "Ethereum" if chain == "ETH" else "Solana"
            chain_emoji = "🔵" if chain == "ETH" else "🟣"

            success_text = (
                f"✅ <b>Chain Selected Successfully!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"{chain_emoji} <b>Selected Chain:</b> {chain_name} ({chain})\n\n"
                "All features have been configured for this blockchain.\n\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "💡 <i>You can change this anytime using /change_chain</i>"
            )

            markup = InlineKeyboardMarkup()
            continue_btn = InlineKeyboardButton("🚀 Continue to Menu", callback_data="mainmenu")
            markup.add(continue_btn)

            try:
                bot.edit_message_text(success_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
                bot.answer_callback_query(call.id, f"✅ {chain_name} selected!")
                print(f"✅ User {user_id} selected chain: {chain}")
            except Exception as e:
                bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")
                bot.answer_callback_query(call.id, f"✅ {chain_name} selected!")
                print(f"❌ Error editing message: {e}")
        else:
            bot.answer_callback_query(call.id, "❌ Failed to set chain. Please try again.", show_alert=True)
        return

    # Handle change chain button
    if call.data == "change_chain":
        chat_id = call.message.chat.id
        user_id = call.from_user.id

        from checkbalance import get_user_chain
        current_chain = get_user_chain(user_id) or "ETH"

        text = (
            f"🔄 <b>CHANGE BLOCKCHAIN</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📊 <b>Current Chain:</b> {current_chain}\n\n"
            "Select the blockchain you'd like to switch to:\n\n"
            "🔵 <b>Ethereum (ETH)</b>\n"
            "• ERC-20 token support\n"
            "• Wide range of DeFi tokens\n"
            "• Established ecosystem\n\n"
            "🟣 <b>Solana (SOL)</b>\n"
            "• Fast and low-cost transactions\n"
            "• SPL token support\n"
            "• Growing ecosystem\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "⚠️ <b>Note:</b> Switching chains will update all wallet addresses and network settings."
        )

        markup = InlineKeyboardMarkup(row_width=2)
        eth_btn = InlineKeyboardButton("🔵 Ethereum (ETH)", callback_data="select_chain_ETH")
        sol_btn = InlineKeyboardButton("🟣 Solana (SOL)", callback_data="select_chain_SOL")
        back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")

        markup.add(eth_btn, sol_btn)
        markup.add(back_btn)

        try:
            bot.delete_message(chat_id, call.message.message_id)
        except Exception:
            pass
        send_section_message(bot, chat_id, "change_chain", text, reply_markup=markup)
        return

    # Handle group reply/close/balance buttons
    if call.data.startswith("group_reply_") or call.data.startswith("group_close_") or call.data.startswith("group_balance_"):
        handle_group_callback(call)
        return

    # Handle CA-related callbacks (cancel, retry)
    if call.data.startswith("ca_cancel_") or call.data.startswith("ca_retry_"):
        handle_ca_callback(call)
        return

    # Handle tx hash related callbacks (cancel, retry)
    if call.data.startswith("tx_"):
        handle_tx_callback(call)
        return

    # Standardized back and menu button handling
    if call.data == "back":
        # Back button should go back one step - this will be handled by specific handlers
        return
    elif call.data == "mainmenu":
        # Menu button should always go to main menu
        user_id = call.from_user.id
        chat_id = call.message.chat.id
        message_id = call.message.message_id

        # Debug: Check chain before showing menu
        from checkbalance import get_user_chain
        current_chain = get_user_chain(user_id)
        print(f"DEBUG [mainmenu]: User {user_id} (chat {chat_id}) current chain = {current_chain}")

        clear_all_waiting_states(user_id)
        try:
            bot.delete_message(chat_id, message_id)
        except:
            pass
        # Pass user_id explicitly to ensure correct chain detection
        start_message(call.message, user_id=user_id)
        return # Important to return here

    # Handle new Meta Solana Trade Bot buttons
    if call.data == "buy_sell":
        handle_buy_sell(call)
        return

    if call.data == "trade_buy":
        handle_trade_buy(call)
        return

    if call.data == "trade_sell":
        handle_trade_sell(call)
        return

    if call.data == "swap":
        handle_swap(call)
        return

    if call.data == "security":
        handle_security(call)
        return

    if call.data.startswith("refresh_price_"):
        user_id = call.from_user.id
        chat_id = call.message.chat.id
        message_id = call.message.message_id
        chain = call.data.split("_")[-1]

        from checkbalance import get_user_chain
        selected_chain = get_user_chain(user_id) or "ETH"
        chain_normalized = str(selected_chain).upper().strip()

        if time.time() - price_cache["last_update"] > 10:
            update_prices()

        if chain_normalized == 'SOL':
            chain_name = "Solana"
            chain_emoji = "🟣"
            price = price_cache["SOL"]
            price_text = f"💰 <b>SOL price {price}</b>"
        else:  # Default to ETH
            chain_name = "Ethereum"
            chain_emoji = "🔵"
            price = price_cache["ETH"]
            price_text = f"💰 <b>ETH price {price}</b>"

        text = (
            f"✨ <b>Welcome to Meta Solana Trade Bot</b>\n\n"
            f"🚀 <b>Medg pump bot {chain_name}</b>\n"
            f"{chain_emoji} <b>Active Chain: {chain_normalized}</b>\n\n"
            f"{price_text}\n\n"
            "🌐 <b>Website:</b> https://medgservice.org/\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "<b>How it works</b>\n\n"
            "1. You can buy & sell tokens and also swap\n\n"
            "2. You can set up a new wallet to keep funds and watch your funds "
            "(note that all your funds are safe with us)\n\n"
            "3. You can connect your wallet to the bot and claim ownership\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "Select an option below to get started:"
        )

        markup = InlineKeyboardMarkup(row_width=2)
        buy_sell = InlineKeyboardButton("✨ Buy & Sell", callback_data="buy_sell")
        swap = InlineKeyboardButton("🔁 Swap", callback_data="swap")
        wallet = InlineKeyboardButton("💳 Wallet", callback_data="balance")
        security = InlineKeyboardButton("🛡 Security", callback_data="security")
        connect_wallet = InlineKeyboardButton("💳 Connect Wallet", callback_data="connect_wallet")
        change_chain = InlineKeyboardButton(f"{chain_emoji} Change Chain", callback_data="change_chain")
        refresh_button = InlineKeyboardButton(f"🔄 Refresh Price", callback_data=f"refresh_price_{chain_normalized}")

        markup.add(buy_sell, swap)
        markup.add(wallet, security)
        markup.add(connect_wallet)
        markup.add(change_chain)
        markup.add(refresh_button)

        try:
            bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=message_id, reply_markup=markup, parse_mode="HTML")
            bot.answer_callback_query(call.id, f"Price updated: {price}")
        except Exception as e:
            print(f"Error refreshing price: {e}")
            bot.answer_callback_query(call.id, "Could not refresh price.", show_alert=True)
        return


    # Stats feature removed (not in menu)

    # Handle wallet generation
    if call.data == "generate_wallet":
        from checkbalance import generate_wallet_for_user, show_balance_menu

        user_id = call.from_user.id
        wallet_address = generate_wallet_for_user(user_id)

        # Get user's selected chain for display
        from checkbalance import get_user_chain
        user_chain = get_user_chain(user_id) or "ETH"

        # Set chain-specific text
        if user_chain == "SOL":
            chain_name = "SOL"
            chain_emoji = "🟣"
            chain_full = "Solana"
        else:  # ETH
            chain_name = "ETH"
            chain_emoji = "🔵"
            chain_full = "Ethereum"

        # Show success message
        success_text = f"""
✅ <b>WALLET GENERATED SUCCESSFULLY!</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💳 <b>YOUR WALLET ADDRESS</b>
<code>{wallet_address}</code>

🎉 <b>Congratulations!</b>
Your secure {chain_full} wallet has been created.

✨ <b>What's Next?</b>
• Deposit {chain_name} to start trading
• Check your balance anytime
• Your funds are safe with us

🔒 <b>Security:</b>
• Keep this address safe
• Use it for all your transactions
• Available 24/7

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Loading your balance menu...</i>
"""

        markup = InlineKeyboardMarkup()
        view_balance_btn = InlineKeyboardButton("💰 View Balance", callback_data="balance")
        markup.add(view_balance_btn)

        try:
            bot.edit_message_text(success_text, call.message.chat.id, call.message.message_id,
                                reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(call.message.chat.id, success_text,
                           reply_markup=markup, parse_mode="HTML")
        return

    # Handle balance callbacks
    if call.data.startswith("balance") or call.data.startswith("withdraw_"):
        print(f"DEBUG: Routing callback {call.data} to handle_balance_callback")

        # Check balance BEFORE adding user to withdrawal waiting state
        if call.data == "balance_withdraw":
            user_id = call.from_user.id

            # Clear all other waiting states before starting withdrawal
            clear_all_waiting_states(user_id)

            from checkbalance import get_user_balance
            balance = get_user_balance(user_id)

            # Ensure balance is a number
            if not isinstance(balance, (int, float)):
                balance = 0.0

            # Only allow withdrawal if balance is greater than 0
            if balance <= 0:
                # Get user's chain for display
                from checkbalance import get_user_chain
                user_chain = get_user_chain(user_id) or "ETH"
                chain_name = user_chain

                # Show insufficient funds message and don't add to waiting state
                no_funds_text = f"""
💸 <b>WITHDRAWAL REQUEST</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

❌ <b>NO BALANCE AVAILABLE FOR WITHDRAWAL</b>
• Current Balance: <b>{balance:.4f} {chain_name}</b>

💡 <b>To withdraw funds:</b>
1. Deposit {chain_name} to your account
2. Try withdrawal again

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
                markup = InlineKeyboardMarkup(row_width=2)
                deposit_btn = InlineKeyboardButton("💳 Deposit Now", callback_data="deposit")
                back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")

                markup.add(deposit_btn, back_btn)

                try:
                    bot.edit_message_text(no_funds_text, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
                except Exception:
                    bot.send_message(call.message.chat.id, no_funds_text, reply_markup=markup, parse_mode="HTML")
                return
            else:
                # Balance is sufficient, add to withdrawal waiting state
                withdrawal_amount_waiting.add(user_id)
                print(f"DEBUG: Added user {user_id} to withdrawal_amount_waiting. Current state: {withdrawal_amount_waiting}")

        handle_balance_callback(call, withdrawal_amount_waiting, deposit_amount_waiting, withdrawal_wallet_waiting, buy_sell_ca_waiting, buy_amount_waiting, sell_amount_waiting, swap_from_ca_waiting, swap_to_ca_waiting, swap_amount_waiting)
        return

    # Handle close balance notification
    if call.data == "close_balance_notification":
        bot.delete_message(call.message.chat.id, call.message.message_id)
        return

    # Handle why connect wallet button (if needed for other features)
    if call.data == "why_connect_wallet":
        why_connect_text = """
🔍 <b>WHY CONNECT YOUR WALLET?</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🛡️ <b>PROTECTION AGAINST BOT CHARGES</b>

When you connect your wallet directly, the bot cannot:
• Take any additional fees or charges
• Access your private keys or seed phrases
• Modify transaction amounts
• Intercept your funds

🔒 <b>HOW IT WORKS</b>

1. <b>Direct Connection:</b> Your wallet connects directly to the blockchain
2. <b>No Intermediary:</b> The bot only provides the withdrawal address
3. <b>You Control:</b> You sign and approve all transactions yourself
4. <b>Transparent Fees:</b> Only network fees apply (visible in your wallet)

⚡ <b>BENEFITS</b>

✅ <b>Zero Bot Fees</b> - No hidden charges or commissions
✅ <b>Full Control</b> - You approve every transaction
✅ <b>Transparency</b> - See exactly what you're paying
✅ <b>Security</b> - Your private keys never leave your device
✅ <b>Speed</b> - Instant processing without manual verification

⚠️ <b>IMPORTANT</b>

• Only network fees (gas) will be charged
• These fees go to the blockchain, not the bot
• You can see all fees before confirming
• Your withdrawal amount is guaranteed

💡 <b>BOTTOM LINE</b>

Connecting your wallet ensures the bot cannot take any charges from your withdrawal. You maintain full control and transparency over your funds.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

        markup = InlineKeyboardMarkup()
        back_btn = InlineKeyboardButton("🔙 Back to Withdrawal", callback_data="balance_withdraw")
        connect_btn = InlineKeyboardButton("🔗 Connect Wallet", callback_data="connect_wallet")

        markup.add(back_btn, connect_btn)

        try:
            bot.edit_message_text(why_connect_text, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(call.message.chat.id, why_connect_text, reply_markup=markup, parse_mode="HTML")
        return

    # Handle deposit retry/cancel buttons
    if call.data == "deposit_retry":
        # Restart the deposit flow
        deposit_amount_waiting.add(call.message.chat.id)
        bot.answer_callback_query(call.id, "Please send the deposit amount")

        deposit_text = """
💳 <b>deposit confirmation</b>

first, please send the amount you deposited (in SOL).

example: 0.5, 1.0, 2.5

💡 <b>format:</b> send only the number
"""

        markup = InlineKeyboardMarkup()
        retry_btn = InlineKeyboardButton("🔄 Retry", callback_data="deposit_retry")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")
        markup.add(retry_btn, cancel_btn)

        bot.edit_message_text(deposit_text, call.message.chat.id, call.message.message_id,
                             reply_markup=markup, parse_mode="HTML")
        return

    if call.data == "deposit_cancel":
        from checkbalance import remove_incomplete_order, get_incomplete_orders
        # Remove the most recent incomplete order
        incomplete_orders = get_incomplete_orders(call.message.chat.id)
        if incomplete_orders:
            remove_incomplete_order(call.message.chat.id, len(incomplete_orders) - 1)
        # Remove from waiting states
        deposit_amount_waiting.discard(call.message.chat.id)
        bot.answer_callback_query(call.id, "Deposit cancelled")
        bot.edit_message_text("❌ <b>Deposit cancelled</b>\n\nYou can start a new deposit anytime.",
                             call.message.chat.id, call.message.message_id, parse_mode="HTML")
        return

    # Handle volume package buttons
    if call.data in [
        "vol_iron", "vol_bronze", "vol_gold", "vol_platinum", "vol_silver", "vol_diamond"
    ]:
        # Volume feature removed - redirect to main menu
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    if call.data == "vol_back":
        # Go back to main menu (one step back from volume)
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return
    elif call.data == "vol_mainmenu":
        # Go to main menu
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    if call.data == "vol_back_ca":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            bot.answer_callback_query(call.id, "🔄 Going back to CA input...")
            bot.delete_message(chat_id, call.message.message_id)
            send_ca_prompt(chat_id, price, "volume")
        return

    if call.data == "eth_ca_confirm":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            # Send success message and delete confirmation message
            bot.answer_callback_query(call.id, "✅ CA confirmed successfully!")
            bot.delete_message(chat_id, call.message.message_id)
            send_eth_trending_payment_instructions(chat_id, price)
        return

    if call.data == "eth_back_ca":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            bot.answer_callback_query(call.id, "🔄 Going back to CA input...")
            bot.delete_message(chat_id, call.message.message_id)
            send_ca_prompt(chat_id, price, "eth_trending")
        return

    if call.data == "sol_ca_confirm":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            # Send success message and delete confirmation message
            bot.answer_callback_query(call.id, "✅ CA confirmed successfully!")
            send_sol_trending_payment_instructions(chat_id, price)
        return

    if call.data == "sol_back_ca":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            bot.answer_callback_query(call.id, "🔄 Going back to CA input...")
            bot.delete_message(chat_id, call.message.message_id)
            send_ca_prompt(chat_id, price, "sol_trending")
        return

    if call.data == "pumpfun_ca_confirm":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            # Send success message and delete confirmation message
            bot.answer_callback_query(call.id, "✅ CA confirmed successfully!")
            bot.delete_message(chat_id, call.message.message_id)
            send_payment_instructions(chat_id, price)
        return

    if call.data == "pumpfun_back_ca":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            bot.answer_callback_query(call.id, "🔄 Going back to CA input...")
            bot.delete_message(chat_id, call.message.message_id)
            send_ca_prompt(chat_id, price, "pumpfun_trending")
        return

    if call.data == "premium":
        # Premium feature removed - redirect to main menu
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    # Handle premium buttons
    # Handle premium/trending buttons (removed features - redirect to main menu)
    if call.data.startswith("premium_") or call.data.startswith("sol_") or call.data.startswith("pumpfun_"):
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    # Handle bump callbacks (removed feature - redirect to main menu)
    if call.data == "startbump" or call.data.startswith("bump_"):
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    elif call.data == "deposit":
        handle_deposit(call)

    # Handle deposit option buttons (ETH or Tokens)
    if call.data == "deposit_eth":
        # Just redirect to the existing deposit_add flow that already works
        call.data = "deposit_add"
        # Don't return - let it fall through to the deposit_add handler below

    if call.data == "deposit_tokens":
        from deposit import handle_deposit_tokens
        handle_deposit_tokens(call)
        return



    # Handle deposit buttons
    if call.data.startswith("deposit_"):
        if call.data == "deposit_add":
            bot.answer_callback_query(call.id)

            # Set user state to waiting for deposit amount
            from user_sessions import set_user_state
            user_id = call.message.chat.id
            set_user_state(user_id, "WAITING_DEPOSIT_AMOUNT")

            # Get user's selected chain
            from checkbalance import get_user_chain
            user_chain = get_user_chain(user_id) or "ETH"

            # Set chain-specific text
            if user_chain == "SOL":
                chain_name = "SOL"
                chain_emoji = "🟣"
            else:  # ETH
                chain_name = "ETH"
                chain_emoji = "🔵"

            text = f"""
{chain_emoji} <b>DEPOSIT {chain_name}</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

How much {chain_name} would you like to deposit?

📝 <b>Instructions:</b>
• Send only the number (e.g., 0.5, 1.25, 5)
• Do not include "{chain_name}" or any text
• You'll receive a wallet address after

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please enter the amount below</i>
"""

            markup = InlineKeyboardMarkup(row_width=2)
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")
            back_btn = InlineKeyboardButton("🔙 Back", callback_data="deposit")
            markup.add(cancel_btn, back_btn)

            bot.send_message(call.message.chat.id, text, reply_markup=markup, parse_mode="HTML")
        elif call.data == "deposit_cancel":
            bot.answer_callback_query(call.id)
            # Clear user state
            from user_sessions import clear_user_state
            user_id = call.message.chat.id
            clear_user_state(user_id)

            # Delete current message and show balance menu
            try:
                bot.delete_message(call.message.chat.id, call.message.message_id)
            except:
                pass
            from checkbalance import show_balance_menu
            show_balance_menu(call)
        elif call.data == "deposit_back":
            # Go back to main menu (one step back from deposit)
            bot.delete_message(call.message.chat.id, call.message.message_id)
            start_message(call.message, user_id=call.from_user.id)
        elif call.data == "deposit_mainmenu":
            # Go to main menu
            bot.delete_message(call.message.chat.id, call.message.message_id)
            start_message(call.message, user_id=call.from_user.id)
        return

    # Handle dexscreener callbacks (removed feature - redirect to main menu)
    if call.data == "dexscreener" or call.data.startswith("dexscreener_"):
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    # Handle connect wallet callbacks (removed feature - show safety message)
    elif call.data == "connect_wallet":
        chat_id = call.message.chat.id
        safety_message = """
⚠️ <b>Feature Removed for Safety Reasons</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🔒 <b>Connect Wallet feature has been removed</b>

This feature has been temporarily disabled to ensure maximum security and protection for all users.

🛡️ <b>Why was it removed?</b>
• Enhanced security protocols
• Protection against potential vulnerabilities
• Ensuring user fund safety

💡 <b>Alternative Options:</b>
• Use the built-in wallet system
• Deposit funds directly to your assigned wallet
• All transactions are secure and monitored

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Your funds remain safe with our secure wallet system.
"""
        # Use fully qualified import to avoid scope conflicts with local imports elsewhere
        from telebot import types as telebot_types
        markup = telebot_types.InlineKeyboardMarkup()
        back_btn = telebot_types.InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
        wallet_btn = telebot_types.InlineKeyboardButton("💳 View Wallet", callback_data="balance")
        markup.add(back_btn, wallet_btn)

        send_section_message(bot, chat_id, "connect_wallet", safety_message, reply_markup=markup)
        return

    elif call.data == "connect" or call.data.startswith("connect_"):
        # Handle other connect-related callbacks (redirect to main menu)
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    elif call.data == "ca_confirm":
        chat_id = call.message.chat.id
        info = temp_ca_info.pop(chat_id, None)
        if info:
            price = info['price']
            # Send success message and delete confirmation message
            bot.answer_callback_query(call.id, "✅ CA confirmed successfully!")
            bot.delete_message(chat_id, call.message.message_id)
            send_payment_instructions(chat_id, price)
        else:
            bot.answer_callback_query(call.id, "❌ No CA info found. Please try again.")
        return

    elif call.data == "verify_payment":
        chat_id = call.message.chat.id
        # Handle verify payment button - same as /sent command
        price = get_user_price(chat_id)

        if price:
            # Handle bump/volume order sent
            send_tx_hash_prompt(chat_id, price)
        else:
            # Check if user has a pending token deposit
            from user_sessions import user_sessions
            pending_token = user_sessions.get(chat_id, {}).get('pending_token_deposit')
            token_name = user_sessions.get(chat_id, {}).get('pending_token_name', 'Unknown Token')
            token_symbol = user_sessions.get(chat_id, {}).get('pending_token_symbol', 'UNKNOWN')

            if pending_token:
                # Create incomplete order for token deposit with name and symbol
                from checkbalance import add_incomplete_order
                import time
                add_incomplete_order(chat_id, f"token_deposit:{pending_token}:{token_name}:{token_symbol}", "N/A", 0, time.time())

                # Clear pending token info
                if chat_id in user_sessions:
                    user_sessions[chat_id].pop('pending_token_deposit', None)
                    user_sessions[chat_id].pop('pending_token_name', None)
                    user_sessions[chat_id].pop('pending_token_symbol', None)

                # Ask for TX hash
                send_tx_hash_prompt(chat_id, f"{token_symbol} Token Deposit")
                return

            # Check if user has incomplete orders (deposits)
            from checkbalance import get_incomplete_orders
            incomplete_orders = get_incomplete_orders(chat_id)

            if incomplete_orders:
                # User has incomplete orders, ask for TX hash directly (amount already provided)
                # Get the most recent incomplete order to show the amount
                latest_order = incomplete_orders[-1]
                amount = latest_order.get('price', 'unknown')

                # Get user's selected chain
                from checkbalance import get_user_chain
                user_chain = get_user_chain(chat_id) or "ETH"
                network_name = "Solana" if user_chain == "SOL" else "Ethereum"

                tx_text = f"""
🔗 <b>Transaction Hash Required</b>

Please send your {network_name} transaction hash below and await immediate confirmation.

⏰ <b>Time Limit:</b> You have 15 minutes to submit your transaction hash.
"""

                # Use fully qualified import to avoid scope conflicts with local imports elsewhere
                from telebot import types as telebot_types
                markup = telebot_types.InlineKeyboardMarkup()
                retry_btn = telebot_types.InlineKeyboardButton("🔄 Retry", callback_data="deposit_retry")
                cancel_btn = telebot_types.InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")
                markup.add(retry_btn, cancel_btn)

                bot.send_message(chat_id, tx_text, reply_markup=markup, parse_mode="HTML")
            else:
                # No orders in progress
                bot.send_message(chat_id,
                    "❌ <b>no orders in progress</b>\n\n"
                    "please start a new order or deposit first.\n\n"
                    "💡 <b>options:</b>\n"
                    "• start a bump order\n"
                    "• make a deposit\n"
                    "• check your balance",
                    parse_mode="HTML"
                )
        return

    elif call.data == "back_ca":
        chat_id = call.message.chat.id
        price = get_user_price(chat_id)
        if price:
            bot.answer_callback_query(call.id, "🔄 Going back to CA input...")
            bot.delete_message(chat_id, call.message.message_id)
            send_ca_prompt(chat_id, price, "general")
        return

    # Handle connect wallet retry/menu buttons (removed feature - redirect to main menu)
    elif call.data == "try_connect_again":
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return
    # Handle connect wallet menu button
    elif call.data == "menu_for_connect":
        bot.delete_message(call.message.chat.id, call.message.message_id)
        start_message(call.message, user_id=call.from_user.id)
        return

    # else:
    #     bot.answer_callback_query(call.id)
    #     bot.send_message(call.message.chat.id, "❌ Unknown action.")


@bot.message_handler(commands=["sent"])
def handle_sent(message):
    chat_id = message.chat.id
    price = get_user_price(chat_id)

    if price:
        # Handle bump/volume order sent
        send_tx_hash_prompt(chat_id, price)
    else:
        # Check if user has a pending token deposit
        from user_sessions import user_sessions
        pending_token = user_sessions.get(chat_id, {}).get('pending_token_deposit')
        token_name = user_sessions.get(chat_id, {}).get('pending_token_name', 'Unknown Token')
        token_symbol = user_sessions.get(chat_id, {}).get('pending_token_symbol', 'UNKNOWN')

        if pending_token:
            # Create incomplete order for token deposit with name and symbol
            from checkbalance import add_incomplete_order
            import time
            add_incomplete_order(chat_id, f"token_deposit:{pending_token}:{token_name}:{token_symbol}", "N/A", 0, time.time())

            # Clear pending token info
            if chat_id in user_sessions:
                user_sessions[chat_id].pop('pending_token_deposit', None)
                user_sessions[chat_id].pop('pending_token_name', None)
                user_sessions[chat_id].pop('pending_token_symbol', None)

            # Ask for TX hash
            send_tx_hash_prompt(chat_id, f"{token_symbol} Token Deposit")
            return

        # Check if user has incomplete orders (deposits)
        from checkbalance import get_incomplete_orders
        incomplete_orders = get_incomplete_orders(chat_id)

        if incomplete_orders:
            # User has incomplete orders, ask for TX hash directly (amount already provided)
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

            # Get the most recent incomplete order to show the amount
            latest_order = incomplete_orders[-1]
            amount = latest_order.get('price', 'unknown')

            tx_text = f"""
🔗 <b>Transaction Hash Required</b>

Please send your Ethereum transaction hash below and await immediate confirmation.

⏰ <b>Time Limit:</b> You have 15 minutes to submit your transaction hash.
"""

            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Retry", callback_data="deposit_retry")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")
            markup.add(retry_btn, cancel_btn)

            bot.send_message(chat_id, tx_text, reply_markup=markup, parse_mode="HTML")
        else:
            # No orders in progress
            bot.send_message(chat_id,
                "❌ <b>no orders in progress</b>\n\n"
                "please start a new order or deposit first.\n\n"
                "💡 <b>options:</b>\n"
                "• start a bump order\n"
                "• make a deposit\n"
                "• check your balance",
                parse_mode="HTML"
            )


@bot.message_handler(commands=["testdeposit"])
def handle_test_deposit(message):
    """Test command to manually trigger deposit flow"""
    chat_id = message.chat.id
    print(f"DEBUG [/testdeposit]: Manually adding user {chat_id} to deposit_amount_waiting")
    deposit_amount_waiting.add(chat_id)
    bot.send_message(chat_id, f"✅ Test: You've been added to deposit_amount_waiting.\n\nNow send any number to test the handler.\n\nVerify: {chat_id in deposit_amount_waiting}", parse_mode="HTML")

# ============================================================================
# SPECIFIC MESSAGE HANDLERS - MUST BE BEFORE BROAD HANDLER
# These handlers check for specific waiting states and must be registered
# BEFORE the broad handler to ensure they match first
# ============================================================================

@bot.message_handler(func=lambda message: message.chat.id in token_contract_waiting)
def handle_token_contract_message(message):
    """Handle token contract address input"""
    chat_id = message.chat.id

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    print(f"DEBUG: Token contract input from user {chat_id}: {message.text}")

    from deposit import handle_token_contract_input
    handle_token_contract_input(message, token_contract_waiting)

# REMOVED: Old deposit handler that was blocking messages
# The deposit flow now uses set_user_state("WAITING_DEPOSIT_AMOUNT") 
# and routes through handle_user_input -> handle_deposit_amount_input

@bot.message_handler(func=lambda message: message.chat.id in withdrawal_amount_waiting)
def handle_withdrawal_amount(message):
    """Handle withdrawal amount input when user is in withdrawal mode"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    print(f"DEBUG: Withdrawal amount handler triggered for user {chat_id}, text: {message.text}")

    # Get user's selected chain for chain-aware messages
    from checkbalance import get_user_chain
    user_chain = get_user_chain(chat_id) or "ETH"
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"

    if message.text:
        # Handle cancel command
        if message.text.lower() in ['/cancel', 'cancel', 'back']:
            withdrawal_amount_waiting.discard(chat_id)

            # Delete the message that triggered this handler and show balance menu
            try:
                bot.delete_message(chat_id, message.message_id)
            except:
                pass

            # Create a fake call object to show balance menu
            from telebot.types import CallbackQuery
            fake_call = type('obj', (object,), {
                'message': message,
                'from_user': message.from_user,
                'data': 'balance'
            })()
            from checkbalance import show_balance_menu
            show_balance_menu(fake_call)
            return

        try:
            amount = float(message.text)

            # Check if user has sufficient balance
            from checkbalance import get_user_balance
            current_balance = get_user_balance(chat_id)

            # Ensure balance is a number
            if not isinstance(current_balance, (int, float)):
                current_balance = 0.0

            if amount <= 0:
                # Remove user from withdrawal waiting state since we're showing error
                withdrawal_amount_waiting.discard(chat_id)
                print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to amount <= 0 error. Current state: {withdrawal_amount_waiting}")

                error_text = f"""
❌ <b>INVALID WITHDRAWAL AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount up to {current_balance:.4f} {chain_name}</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn, cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
            elif amount > current_balance:
                # Remove user from withdrawal waiting state since we're showing error
                withdrawal_amount_waiting.discard(chat_id)
                print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to insufficient balance error. Current state: {withdrawal_amount_waiting}")

                error_text = f"""
❌ <b>INSUFFICIENT BALANCE</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}

💰 <b>Amount Requested:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}
📉 <b>Shortfall:</b> {amount - current_balance:.4f} {chain_name}

💡 <b>Please enter an amount within your available balance</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn, cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
            else:
                # Valid amount, ask for wallet address
                withdrawal_amount_waiting.discard(chat_id)

                # Store withdrawal amount and chain in session
                from user_sessions import user_sessions
                if chat_id not in user_sessions:
                    user_sessions[chat_id] = {}
                user_sessions[chat_id]['pending_withdrawal_amount'] = amount
                user_sessions[chat_id]['pending_withdrawal_chain'] = user_chain

                # Chain-specific wallet prompt
                if user_chain == "SOL":
                    wallet_format = "Base58 encoded (32-44 characters)"
                    wallet_example = "5pMYukXy3jpxdMg4KLs72uPuvcWhjyGvozqnHBiudGKp"
                    network_name = "Solana"
                    network_warning = "• Make sure it's a Solana address\n• Do NOT send Ethereum or other chain addresses"
                else:
                    wallet_format = "0x + 40 characters"
                    wallet_example = "0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb"
                    network_name = "Ethereum"
                    network_warning = "• Make sure it's an Ethereum address\n• Do NOT send BEP-20, TRC-20, or other chain addresses"

                wallet_prompt_text = f"""
📬 <b>ENTER WITHDRAWAL ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}
💰 <b>WITHDRAWAL AMOUNT:</b> {amount:.4f} {chain_name}

Please enter your {network_name} wallet address to receive the funds:

<b>Format:</b> {wallet_format}
<b>Example:</b> <code>{wallet_example}</code>

⚠️ <b>IMPORTANT:</b>
• Double-check your address before sending
• Funds sent to wrong address cannot be recovered
{network_warning}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send your wallet address below</i>
"""

                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")
                back_btn = InlineKeyboardButton("🔙 Back", callback_data="balance")

                markup.add(cancel_btn, back_btn)

                bot.send_message(chat_id, wallet_prompt_text, reply_markup=markup, parse_mode="HTML")

                # Add to withdrawal wallet waiting set
                withdrawal_wallet_waiting.add(chat_id)
                return

        except ValueError:
            # Remove user from withdrawal waiting state since we're showing error
            withdrawal_amount_waiting.discard(chat_id)
            print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to invalid input (ValueError). Current state: {withdrawal_amount_waiting}")

            error_text = f"""
❌ <b>INVALID INPUT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>What you sent:</b> "{message.text}"
💡 <b>Expected:</b> A valid number (e.g., 5.5, 10, 25.75)

📊 <b>Valid Examples:</b>
• 5.5 (minimum withdrawal)
• 10.25
• 50
• 100.75

⚠️ <b>Please enter only numbers, no text or special characters</b>
"""
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

            markup.add(retry_btn)
            markup.add(cancel_btn)

            bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
            return

@bot.message_handler(func=lambda message: message.chat.id in swap_from_ca_waiting)
def handle_swap_from_ca_input(message):
    """Handle swap FROM token CA input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Swap FROM CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"
    network_name = "Solana Mainnet" if user_chain == "SOL" else "Ethereum Mainnet"
    token_standard = "SPL" if user_chain == "SOL" else "ERC-20"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_from_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    swap_from_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching FROM token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Shorten address for display
    short_address = contract_address[:6] + '...' + contract_address[-4:]

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Store FROM token info in session
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['swap_from_ca'] = contract_address
    user_sessions[chat_id]['swap_from_name'] = token_name
    user_sessions[chat_id]['swap_from_symbol'] = token_symbol

    # Show FROM token details and ask for TO token
    token_details_text = f"""
✅ <b>FROM TOKEN VERIFIED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>FROM TOKEN DETAILS:</b>

<b>Token Name:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}

<b>Contract Address:</b>
<code>{contract_address}</code>

<b>Short Address:</b> {short_address}
<b>Network:</b> {network_name}
<b>Standard:</b> {token_standard}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>Step 2: Enter the token you want to swap TO</b>

Please enter the contract address of the token you want to receive:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the TO token contract address below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="swap")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to swap_to_ca_waiting set
    swap_to_ca_waiting.add(chat_id)

    bot.send_message(chat_id, token_details_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in swap_to_ca_waiting)
def handle_swap_to_ca_input(message):
    """Handle swap TO token CA input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Swap TO CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_to_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    swap_to_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching TO token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Store TO token info in session
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['swap_to_ca'] = contract_address
    user_sessions[chat_id]['swap_to_name'] = token_name
    user_sessions[chat_id]['swap_to_symbol'] = token_symbol

    # Get FROM token info
    from_ca = user_sessions.get(chat_id, {}).get('swap_from_ca')
    from_name = user_sessions.get(chat_id, {}).get('swap_from_name', 'Unknown')
    from_symbol = user_sessions.get(chat_id, {}).get('swap_from_symbol', 'TOKEN')

    # Show both token details and ask for amount
    swap_details_text = f"""
✅ <b>SWAP DETAILS CONFIRMED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📤 <b>FROM:</b>
<b>Token:</b> {html_escape(from_name)}
<b>Symbol:</b> {html_escape(from_symbol)}
<b>Contract:</b> <code>{from_ca}</code>

⬇️

📥 <b>TO:</b>
<b>Token:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}
<b>Contract:</b> <code>{contract_address}</code>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>How much {from_symbol} do you want to swap?</b>

📝 <b>Instructions:</b>
• Enter the amount of {from_symbol} to swap
• Example: 100, 500, 1000
• Do not include "{from_symbol}" or any text

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the amount below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="swap")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to swap_amount_waiting set
    swap_amount_waiting.add(chat_id)

    bot.send_message(chat_id, swap_details_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in swap_amount_waiting)
def handle_swap_amount_input(message):
    """Handle swap amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 100
• 500
• 1000
• 5000

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_amount_waiting.discard(chat_id)
        return

    # Validate amount
    if amount <= 0:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.2f}

💡 <b>Please enter a valid amount greater than 0</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_amount_waiting.discard(chat_id)
        return

    # Valid amount - process swap
    swap_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    from_ca = user_sessions.get(chat_id, {}).get('swap_from_ca')
    from_name = user_sessions.get(chat_id, {}).get('swap_from_name', 'Unknown')
    from_symbol = user_sessions.get(chat_id, {}).get('swap_from_symbol', 'TOKEN')
    to_ca = user_sessions.get(chat_id, {}).get('swap_to_ca')
    to_name = user_sessions.get(chat_id, {}).get('swap_to_name', 'Unknown')
    to_symbol = user_sessions.get(chat_id, {}).get('swap_to_symbol', 'TOKEN')

    success_text = f"""
✅ <b>SWAP ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>SWAP DETAILS:</b>

📤 <b>FROM:</b>
<b>Token:</b> {from_name} ({from_symbol})
<b>Amount:</b> {amount:.2f} {from_symbol}
<b>Contract:</b> <code>{from_ca}</code>

⬇️

📥 <b>TO:</b>
<b>Token:</b> {to_name} ({to_symbol})
<b>Contract:</b> <code>{to_ca}</code>

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>swap_{int(time.time())}</b>

💡 <b>You will receive {to_symbol} tokens once the swap is processed</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Swap order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

    # Clear swap session data
    if chat_id in user_sessions:
        user_sessions[chat_id].pop('swap_from_ca', None)
        user_sessions[chat_id].pop('swap_from_name', None)
        user_sessions[chat_id].pop('swap_from_symbol', None)
        user_sessions[chat_id].pop('swap_to_ca', None)
        user_sessions[chat_id].pop('swap_to_name', None)
        user_sessions[chat_id].pop('swap_to_symbol', None)

@bot.message_handler(func=lambda message: message.chat.id in buy_amount_waiting)
def handle_buy_amount_input(message):
    """Handle buy amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 0.1
• 0.5
• 1.25
• 5

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_buy")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_amount_waiting.discard(chat_id)
        return

    # Validate amount
    from checkbalance import get_user_balance, get_user_chain
    user_balance = get_user_balance(chat_id)
    chain_name = get_user_chain(chat_id) or "ETH"

    if amount <= 0 or amount > user_balance:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {user_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount</b>
• Amount must be greater than 0
• Amount cannot exceed your balance

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_buy")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_amount_waiting.discard(chat_id)
        return

    # Valid amount - process buy
    buy_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    # Process the buy order
    from checkbalance import update_user_balance, get_user_chain
    chain_name = get_user_chain(chat_id) or "ETH"
    new_balance = update_user_balance(chat_id, -amount, f"buy_{token_symbol}_{int(time.time())}")

    success_text = f"""
✅ <b>BUY ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>ORDER DETAILS:</b>
<b>Token:</b> {token_name} ({token_symbol})
<b>Amount Spent:</b> {amount:.4f} {chain_name}
<b>Contract:</b> <code>{token_ca}</code>

💰 <b>YOUR BALANCE:</b>
<b>Remaining {chain_name}:</b> {new_balance:.4f} {chain_name}

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>buy_{int(time.time())}</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Buy order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in sell_amount_waiting)
def handle_sell_amount_input(message):
    """Handle sell amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 100
• 500
• 1000
• 5000

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        sell_amount_waiting.discard(chat_id)
        return

    # Validate amount
    if amount <= 0:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.2f}

💡 <b>Please enter a valid amount greater than 0</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        sell_amount_waiting.discard(chat_id)
        return

    # Valid amount - process sell
    sell_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    success_text = f"""
✅ <b>SELL ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>ORDER DETAILS:</b>
<b>Token:</b> {token_name} ({token_symbol})
<b>Amount Sold:</b> {amount:.2f} {token_symbol}
<b>Contract:</b> <code>{token_ca}</code>

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>sell_{int(time.time())}</b>

💡 <b>Estimated ETH Received:</b>
• You will receive ETH once the order is processed
• Check your balance after completion

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Sell order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in buy_sell_ca_waiting)
def handle_buy_sell_ca_input(message):
    """Handle buy/sell contract address input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Buy/Sell CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"
    network_name = "Solana Mainnet" if user_chain == "SOL" else "Ethereum Mainnet"
    token_standard = "SPL" if user_chain == "SOL" else "ERC-20"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="buy_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_sell_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    buy_sell_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Shorten address for display
    short_address = contract_address[:6] + '...' + contract_address[-4:]

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Show token details and buy/sell options
    token_details_text = f"""
✅ <b>TOKEN VERIFIED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>PROJECT DETAILS:</b>

<b>Token Name:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}

<b>Contract Address:</b>
<code>{contract_address}</code>

<b>Short Address:</b> {short_address}
<b>Network:</b> {network_name}
<b>Standard:</b> {token_standard}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>What would you like to do?</b>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)

    # Store token info in session for later use
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['trading_token_ca'] = contract_address
    user_sessions[chat_id]['trading_token_name'] = token_name
    user_sessions[chat_id]['trading_token_symbol'] = token_symbol

    buy_btn = InlineKeyboardButton(f"💰 Buy {token_symbol}", callback_data="trade_buy")
    sell_btn = InlineKeyboardButton(f"💸 Sell {token_symbol}", callback_data="trade_sell")
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")

    markup.add(buy_btn, sell_btn)
    markup.add(back_btn)

    bot.send_message(chat_id, token_details_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in withdrawal_wallet_waiting)
def handle_withdrawal_wallet_address(message):
    """Handle withdrawal wallet address input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    wallet_address = message.text.strip()

    print(f"DEBUG: Withdrawal wallet address from user {chat_id}: {wallet_address}")

    # Get user's chain from session (stored when amount was entered) or from user settings
    from user_sessions import user_sessions
    user_chain = user_sessions.get(chat_id, {}).get('pending_withdrawal_chain')
    if not user_chain:
        from checkbalance import get_user_chain
        user_chain = get_user_chain(chat_id) or "ETH"
    
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"

    # Validate address based on chain
    from deposit import is_valid_eth_address, is_valid_sol_address

    if user_chain == "SOL":
        is_valid = is_valid_sol_address(wallet_address)
        valid_format_text = """✅ <b>Valid Solana Format:</b>
• Base58 encoded characters
• 32-44 characters long
• No special characters

<b>Example:</b>
<code>5pMYukXy3jpxdMg4KLs72uPuvcWhjyGvozqnHBiudGKp</code>"""
    else:
        is_valid = is_valid_eth_address(wallet_address)
        valid_format_text = """✅ <b>Valid Ethereum Format:</b>
• Must start with 0x
• Must have exactly 42 characters total
• Only hexadecimal characters (0-9, a-f, A-F)

<b>Example:</b>
<code>0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb</code>"""

    if not is_valid:
        error_text = f"""
❌ <b>INVALID WALLET ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}

The address you entered is not a valid {chain_name} address.

{valid_format_text}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again with a valid {chain_name} address</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        withdrawal_wallet_waiting.discard(chat_id)

        # Clear pending withdrawal
        if chat_id in user_sessions and 'pending_withdrawal_amount' in user_sessions[chat_id]:
            del user_sessions[chat_id]['pending_withdrawal_amount']
        if chat_id in user_sessions and 'pending_withdrawal_chain' in user_sessions[chat_id]:
            del user_sessions[chat_id]['pending_withdrawal_chain']
        return

    # Valid wallet address, process withdrawal
    withdrawal_wallet_waiting.discard(chat_id)

    # Get withdrawal amount from session
    amount = user_sessions.get(chat_id, {}).get('pending_withdrawal_amount', 0)

    if amount <= 0:
        bot.send_message(chat_id, "❌ <b>Error:</b> Withdrawal amount not found. Please try again.", parse_mode="HTML")
        return

    # Clear pending withdrawal from session
    if chat_id in user_sessions and 'pending_withdrawal_amount' in user_sessions[chat_id]:
        del user_sessions[chat_id]['pending_withdrawal_amount']
    if chat_id in user_sessions and 'pending_withdrawal_chain' in user_sessions[chat_id]:
        del user_sessions[chat_id]['pending_withdrawal_chain']

    # Process withdrawal
    from checkbalance import update_user_balance
    new_balance = update_user_balance(chat_id, -amount, f"withdraw_{int(time.time())}")

    withdrawal_text = f"""
✅ <b>WITHDRAWAL PROCESSED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Chain:</b> {chain_name}

💰 <b>WITHDRAWAL DETAILS</b>
• Amount: <b>{amount:.4f} {chain_name}</b>
• To Address: <code>{wallet_address}</code>
• Remaining Balance: <b>{new_balance:.4f} {chain_name}</b>
• Transaction ID: <b>withdraw_{int(time.time())}</b>

⏰ <b>PROCESSING TIME</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>24 hours</b>
• You'll be notified when completed

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Withdrawal request submitted at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
    refresh_btn = InlineKeyboardButton("🔄 Refresh", callback_data="balance")

    markup.add(back_btn, refresh_btn)

    bot.send_message(chat_id, withdrawal_text, reply_markup=markup, parse_mode="HTML")

    # Send withdrawal request to admin group
    from bot_interations import send_withdrawal_request_to_group
    user_username = message.from_user.username or message.from_user.first_name or "Unknown"
    send_withdrawal_request_to_group(
        user=user_username,
        user_id=chat_id,
        amount=amount,
        chain=chain_name,
        wallet_address=wallet_address,
        user_chat_id=chat_id
    )

@bot.message_handler(func=lambda message: message.chat.id in custom_withdrawal_waiting)
def handle_custom_withdrawal(message):
    """Handle custom withdrawal amounts when user is in withdrawal mode"""
    chat_id = message.chat.id

    if message.text:
        # Handle cancel command
        if message.text.lower() in ['/cancel', 'cancel', 'back']:
            custom_withdrawal_waiting.discard(chat_id)

            # Delete the message that triggered this handler and show balance menu
            try:
                bot.delete_message(chat_id, message.message_id)
            except:
                pass

            # Create a fake call object to show balance menu
            from telebot.types import CallbackQuery
            fake_call = type('obj', (object,), {
                'message': message,
                'from_user': message.from_user,
                'data': 'balance'
            })()
            from checkbalance import show_balance_menu
            show_balance_menu(fake_call)
            return

        try:
            amount = float(message.text)
            if 0.01 <= amount <= 100:  # Reasonable withdrawal range
                # Check if user has sufficient balance
                from checkbalance import get_user_balance, update_user_balance

                current_balance = get_user_balance(chat_id)

                # Ensure balance is a number
                if not isinstance(current_balance, (int, float)):
                    current_balance = 0.0

                if current_balance >= amount:
                    # Process withdrawal
                    from checkbalance import get_user_chain
                    chain_name = get_user_chain(chat_id) or "ETH"
                    new_balance = update_user_balance(chat_id, -amount, f"withdraw_custom_{int(time.time())}")

                    withdrawal_text = f"""
✅ <b>WITHDRAWAL PROCESSED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>WITHDRAWAL DETAILS</b>
• Amount Withdrawn: <b>{amount:.4f} {chain_name}</b>
• Remaining Balance: <b>{new_balance:.4f} {chain_name}</b>
• Transaction ID: <b>withdraw_custom_{int(time.time())}</b>

⏰ <b>PROCESSING TIME</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>24 hours</b>
• You'll be notified when completed

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Withdrawal request submitted at {time.strftime('%H:%M:%S UTC')}</i>
"""

                    markup = InlineKeyboardMarkup()
                    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
                    refresh_btn = InlineKeyboardButton("🔄 Refresh", callback_data="balance")

                    markup.add(back_btn, refresh_btn)

                    bot.send_message(chat_id, withdrawal_text, reply_markup=markup, parse_mode="HTML")
                    custom_withdrawal_waiting.discard(chat_id)
                    return
                else:
                    from checkbalance import get_user_chain
                    chain_name = get_user_chain(chat_id) or "ETH"
                    error_text = f"""
❌ <b>INSUFFICIENT BALANCE</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Requested:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}
📉 <b>Shortfall:</b> {amount - current_balance:.4f} {chain_name}

💡 <b>Please enter an amount within your available balance</b>
"""
                    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                    markup = InlineKeyboardMarkup()
                    retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                    markup.add(retry_btn)
                    markup.add(cancel_btn)

                    bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                    return
            else:
                from checkbalance import get_user_chain
                chain_name = get_user_chain(chat_id) or "ETH"
                error_text = f"""
❌ <b>INVALID WITHDRAWAL AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
📊 <b>Valid Range:</b> 0.01 - 100 {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount between 0.01 and 100 {chain_name}</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup()
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn)
                markup.add(cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
        except ValueError:
            error_text = f"""
❌ <b>INVALID INPUT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>What you sent:</b> "{message.text}"
💡 <b>Expected:</b> A valid number (e.g., 5.5, 10, 25.75)

📊 <b>Valid Examples:</b>
• 5.5 (minimum withdrawal)
• 10.25
• 50
• 100.75

⚠️ <b>Please enter only numbers, no text or special characters</b>
"""
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

            markup.add(retry_btn)
            markup.add(cancel_btn)

            bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
            return

# ============================================================================
# BROAD MESSAGE HANDLER - MUST BE AFTER ALL SPECIFIC HANDLERS
# This handler catches all non-command messages and routes based on state
# ============================================================================

@bot.message_handler(func=lambda message: bool(message.text) and (not message.text.startswith('/')) and (not is_admin_group(message.chat.id)))
def handle_user_input(message):
    """MAIN INPUT HANDLER - Routes based on user's current state"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        return
    processed_messages.add(message_id)

    # Get user's current state
    from user_sessions import get_user_state, clear_user_state
    state = get_user_state(chat_id)

    print(f"DEBUG [handle_user_input]: User {chat_id} sent '{message.text}' | State: {state}")

    if is_user_waiting_for_ca(chat_id):
        handle_ca_input(message, send_payment_instructions, temp_ca_info)
        return

    # Route based on state
    if state == "WAITING_DEPOSIT_AMOUNT":
        handle_deposit_amount_input(message)
    elif state == "WAITING_WITHDRAWAL_AMOUNT":
        handle_withdrawal_amount_input(message)
    elif state == "WAITING_WITHDRAWAL_ADDRESS":
        handle_withdrawal_address_input(message)
    elif state == "WAITING_BUY_SELL_CA":
        handle_buy_sell_ca_input(message)
    elif state == "WAITING_BUY_AMOUNT":
        handle_buy_amount_input(message)
    elif state == "WAITING_SELL_AMOUNT":
        handle_sell_amount_input(message)
    elif state == "WAITING_SWAP_FROM_CA":
        handle_swap_from_ca_input(message)
    elif state == "WAITING_SWAP_TO_CA":
        handle_swap_to_ca_input(message)
    elif state == "WAITING_SWAP_AMOUNT":
        handle_swap_amount_input(message)
    elif state == "WAITING_TOKEN_CA":
        from deposit import handle_token_contract_input
        handle_token_contract_input(message, token_contract_waiting)
    elif chat_id in tx_hash_waiting:
        # Handle TX hash submission (existing flow)
        handle_tx_hash_input(message)
    else:
        # Check if user has incomplete orders (deposit flow) - they might be sending tx_hash
        from checkbalance import get_incomplete_orders
        incomplete_orders = get_incomplete_orders(chat_id)

        # If user has incomplete orders, check if message is a valid tx_hash
        if incomplete_orders:
            # Check if the message looks like a tx_hash
            if message.text and is_valid_tx_hash(message.text.strip()):
                print(f"DEBUG [handle_user_input]: User {chat_id} has incomplete orders, processing as tx_hash")
                handle_tx_hash_input(message)
            else:
                print(f"DEBUG [handle_user_input]: User {chat_id} has incomplete orders but message is not a valid tx_hash, ignoring")
        else:
            # No specific state - could be random message or old flow
            print(f"DEBUG [handle_user_input]: No state for user {chat_id}, ignoring")

def handle_tx_hash_input(message):
    """Handle transaction hash input from users"""
    chat_id = message.chat.id
    message_id = message.message_id

    print(f"DEBUG [handle_tx_hash_input]: Called for user {chat_id}, message_id {message_id}, text: '{message.text}'")

    # Note: Duplicate prevention is already handled by handle_user_input before calling this function

    # Check for incomplete orders first (deposit flow)
    from checkbalance import get_incomplete_orders, remove_incomplete_order
    from bot_interations import send_payment_verification_to_group
    incomplete_orders = get_incomplete_orders(chat_id)
    print(f"DEBUG [handle_tx_hash_input]: Incomplete orders for user {chat_id}: {incomplete_orders}")

    if incomplete_orders and is_valid_tx_hash(message.text.strip()):
        tx_hash = message.text.strip()
        print(f"DEBUG [handle_tx_hash_input]: Valid tx_hash found: {tx_hash}")

        # Get the most recent incomplete order
        latest_order = incomplete_orders[-1]
        amount = latest_order.get('price', 0)
        order_type = latest_order.get('order_type', 'deposit')
        print(f"DEBUG [handle_tx_hash_input]: Latest order - amount: {amount}, order_type: {order_type}")

        # Check if this is a token deposit
        if order_type.startswith('token_deposit:'):
            # Extract info from order_type (format: "token_deposit:0x123...:TokenName:SYMBOL")
            parts = order_type.split(':')
            if len(parts) >= 4:
                contract_address = parts[1]
                token_name = parts[2]
                token_symbol = parts[3]
            else:
                # Fallback for old format
                contract_address = order_type.replace('token_deposit:', '').split(':')[0]
                token_name = "Unknown Token"
                token_symbol = "TOKEN"

            # For token deposits: price = amount, ca = contract_address
            price = f"{amount:.4f} {token_symbol}"
            ca = contract_address
            print(f"DEBUG [handle_tx_hash_input]: Token deposit - price: {price}, ca: {ca}")
        else:
            # Native deposit for the user's selected chain
            from checkbalance import get_user_chain
            chain_name = get_user_chain(chat_id) or "ETH"
            price = f"{amount:.4f} {chain_name}"
            ca = chain_name
            print(f"DEBUG [handle_tx_hash_input]: {chain_name} deposit - price: {price}, ca: {ca}")

        # Send to admin group for verification with reply/change balance/close buttons
        user = message.from_user.username or message.from_user.id
        print(f"DEBUG [handle_tx_hash_input]: Preparing to send payment verification to group - user: {user}, price: {price}, ca: {ca}, tx_hash: {tx_hash}")

        try:
            send_payment_verification_to_group(user, price, ca, tx_hash, user_chat_id=chat_id)
            print(f"DEBUG [handle_tx_hash_input]: Successfully sent payment verification to group")
        except Exception as e:
            print(f"DEBUG [handle_tx_hash_input]: ERROR sending to group: {e}")
            import traceback
            traceback.print_exc()

        # Remove the incomplete order since it's now pending admin approval
        print(f"DEBUG [handle_tx_hash_input]: Removing incomplete order at index {len(incomplete_orders) - 1}")
        remove_incomplete_order(chat_id, len(incomplete_orders) - 1)
        print(f"DEBUG [handle_tx_hash_input]: Removed incomplete order")

        # Also remove user from deposit waiting state if they're still in it
        deposit_amount_waiting.discard(chat_id)
        print(f"DEBUG: Removed user {chat_id} from deposit_amount_waiting after successful TX hash submission. Current state: {deposit_amount_waiting}")

        # Notify user that deposit is pending admin approval
        print(f"DEBUG [handle_tx_hash_input]: Preparing to send confirmation message to user {chat_id}")
        try:
            bot.send_message(chat_id,
                f"✅ <b>tx hash received successfully, please wait while i confirm this immediately</b>\n\n"
                f"⏱️ <b>time may take up to a minute depending on network congestions</b>",
                parse_mode="HTML"
            )
            print(f"DEBUG [handle_tx_hash_input]: Successfully sent confirmation message to user {chat_id}")
        except Exception as e:
            print(f"DEBUG [handle_tx_hash_input]: ERROR sending confirmation to user: {e}")
            import traceback
            traceback.print_exc()
        return

    # Check why we didn't process as incomplete order
    if not incomplete_orders:
        print(f"DEBUG [handle_tx_hash_input]: No incomplete orders found for user {chat_id}")
    elif not is_valid_tx_hash(message.text.strip() if message.text else ""):
        print(f"DEBUG [handle_tx_hash_input]: Invalid tx_hash format: '{message.text}'")

    # Handle tx_hash_waiting flow (other payment flows)
    if chat_id in tx_hash_waiting:
        print(f"DEBUG [handle_tx_hash_input]: User {chat_id} is in tx_hash_waiting")
        tx_hash = message.text.strip()
        if is_valid_tx_hash(tx_hash):
            waiting_data = tx_hash_waiting[chat_id]
            price = waiting_data['price']
            ca = waiting_data['ca']
            user = message.from_user.username or message.from_user.id
            send_payment_verification_to_group(user, price, ca, tx_hash, user_chat_id=chat_id)
            bot.send_message(chat_id, "✅ <b>tx hash received successfully, please wait while i confirm this immediately</b>\n\n⏱️ <b>time may take up to a minute depending on network congestions</b>", parse_mode="HTML")
            tx_hash_waiting.pop(chat_id, None)
        else:
            # Invalid tx hash - show retry options
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                InlineKeyboardButton("🔄 Retry", callback_data="tx_retry"),
                InlineKeyboardButton("❌ Cancel", callback_data="tx_cancel")
            )
            bot.send_message(chat_id, "❌ <b>Invalid Transaction Hash</b>\nPlease send a valid Ethereum or Solana transaction hash.", reply_markup=markup)
        return

    # If we reach here, nothing matched
    print(f"DEBUG [handle_tx_hash_input]: Function completed without processing - user {chat_id} not in incomplete_orders or tx_hash_waiting")
    print(f"DEBUG [handle_tx_hash_input]: Incomplete orders: {incomplete_orders}")
    print(f"DEBUG [handle_tx_hash_input]: In tx_hash_waiting: {chat_id in tx_hash_waiting}")

def handle_deposit_amount_input(message):
    """Handle deposit amount input"""
    chat_id = message.chat.id
    from user_sessions import clear_user_state
    from checkbalance import get_user_chain

    print(f"DEBUG [handle_deposit_amount_input]: Processing amount '{message.text}'")

    # Get user's selected chain
    user_chain = get_user_chain(chat_id) or "ETH"

    # Set chain-specific variables
    if user_chain == "SOL":
        chain_name = "SOL"
        chain_emoji = "🟣"
        chain_full = "Solana"
        network_name = "Solana Mainnet"
    else:
        chain_name = "ETH"
        chain_emoji = "🔵"
        chain_full = "Ethereum"
        network_name = "Ethereum Mainnet"

    try:
        amount = float(message.text.strip())
        print(f"DEBUG: Parsed amount: {amount}")

        # Handle deposits
        if amount > 0:
            # Create an incomplete order for deposit tracking
            from checkbalance import add_incomplete_order
            import time
            add_incomplete_order(chat_id, "deposit", "N/A", amount, time.time())

            # Clear user state
            clear_user_state(chat_id)

            # Show wallet with specific amount (use user's assigned wallet)
            from checkbalance import get_user_wallet
            user_wallet = get_user_wallet(chat_id)

            if not user_wallet:
                # If user doesn't have a wallet, generate one first
                from checkbalance import generate_wallet_for_user
                user_wallet = generate_wallet_for_user(chat_id)

            deposit_address = code_wrap(user_wallet)

            text = (
                f"{chain_emoji} <b>WALLET GENERATED</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Make a deposit of <b>{amount:.4f} {chain_name}</b> to the address below:\n\n"
                f"💳 <b>WALLET ADDRESS:</b>\n"
                f"{deposit_address}\n\n"
                f"🌐 <b>NETWORK:</b> {network_name}\n\n"
                f"⚠️ <b>IMPORTANT:</b>\n"
                f"• Send only {chain_name} to this address\n"
                f"• Make sure you're on {network_name}\n"
                f"• Do NOT send from other chains\n"
                f"• Double-check the address before sending\n\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "💡 <i>After sending, click Verify Payment below</i>"
            )

            # Add Verify Payment button
            markup = InlineKeyboardMarkup()
            verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
            back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
            markup.add(verify_btn)
            markup.add(back_btn)

            bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
        else:
            # Clear user state since we're showing error
            clear_user_state(chat_id)

            error_text = f"""
❌ <b>INVALID DEPOSIT AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}

💡 <b>Please enter a valid amount greater than 0</b>
"""
            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="deposit_add")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")

            markup.add(retry_btn)
            markup.add(cancel_btn)

            bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
            return
    except ValueError:
        # Clear user state since we're showing error
        clear_user_state(chat_id)

        error_text = f"""
❌ <b>INVALID INPUT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>What you sent:</b> "{message.text}"
💡 <b>Expected:</b> A valid number (e.g., 0.5, 1.0, 2.5)

📊 <b>Valid Examples:</b>
• 0.1
• 0.5
• 1.25
• 5

⚠️ <b>Please enter only numbers, no text or special characters</b>
"""
        markup = InlineKeyboardMarkup()
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="deposit_add")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit_cancel")

        markup.add(retry_btn)
        markup.add(cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        return

# OLD CATCH-ALL HANDLER - DISABLED
# This is now handled by handle_user_input above
# @bot.message_handler(func=lambda message: not message.text.startswith('/') and message.chat.id != group_chat_id)
def handle_contract_address_or_tx_OLD_DISABLED(message):
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    print(f"DEBUG: Withdrawal amount handler triggered for user {chat_id}, text: {message.text}")

    if message.text:
        # Handle cancel command
        if message.text.lower() in ['/cancel', 'cancel', 'back']:
            withdrawal_amount_waiting.discard(chat_id)

            # Delete the message that triggered this handler and show balance menu
            try:
                bot.delete_message(chat_id, message.message_id)
            except:
                pass

            # Create a fake call object to show balance menu
            from telebot.types import CallbackQuery
            fake_call = type('obj', (object,), {
                'message': message,
                'from_user': message.from_user,
                'data': 'balance'
            })()
            from checkbalance import show_balance_menu
            show_balance_menu(fake_call)
            return

        try:
            amount = float(message.text)

            # Check if user has sufficient balance
            from checkbalance import get_user_balance
            current_balance = get_user_balance(chat_id)

            # Ensure balance is a number
            if not isinstance(current_balance, (int, float)):
                current_balance = 0.0

            if amount <= 0:
                # Remove user from withdrawal waiting state since we're showing error
                withdrawal_amount_waiting.discard(chat_id)
                print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to amount <= 0 error. Current state: {withdrawal_amount_waiting}")

                from checkbalance import get_user_chain
                chain_name = get_user_chain(chat_id) or "ETH"
                error_text = f"""
❌ <b>INVALID WITHDRAWAL AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount up to {current_balance:.4f} {chain_name}</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn, cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
            elif amount > current_balance:
                # Remove user from withdrawal waiting state since we're showing error
                withdrawal_amount_waiting.discard(chat_id)
                print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to insufficient balance error. Current state: {withdrawal_amount_waiting}")

                from checkbalance import get_user_chain
                chain_name = get_user_chain(chat_id) or "ETH"
                error_text = f"""
❌ <b>INSUFFICIENT BALANCE</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Requested:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}
📉 <b>Shortfall:</b> {amount - current_balance:.4f} {chain_name}

💡 <b>Please enter an amount within your available balance</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn, cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
            else:
                # Valid amount, ask for wallet address
                withdrawal_amount_waiting.discard(chat_id)

                # Store withdrawal amount in session
                from user_sessions import user_sessions
                if chat_id not in user_sessions:
                    user_sessions[chat_id] = {}
                user_sessions[chat_id]['pending_withdrawal_amount'] = amount

                from checkbalance import get_user_chain
                user_chain = get_user_chain(chat_id) or "ETH"
                chain_name = user_chain
                chain_emoji = "🟣" if user_chain == "SOL" else "🔵"
                user_sessions[chat_id]['pending_withdrawal_chain'] = user_chain

                if user_chain == "SOL":
                    wallet_format = "Base58 encoded (32-44 characters)"
                    wallet_example = "5pMYukXy3jpxdMg4KLs72uPuvcWhjyGvozqnHBiudGKp"
                    network_name = "Solana"
                    network_warning = "• Make sure it's a Solana address\n• Do NOT send Ethereum or other chain addresses"
                else:
                    wallet_format = "0x + 40 characters"
                    wallet_example = "0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb"
                    network_name = "Ethereum"
                    network_warning = "• Make sure it's an Ethereum address\n• Do NOT send BEP-20, TRC-20, or other chain addresses"

                wallet_prompt_text = f"""
📬 <b>ENTER WITHDRAWAL ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}
💰 <b>WITHDRAWAL AMOUNT:</b> {amount:.4f} {chain_name}

Please enter your {network_name} wallet address to receive the funds:

<b>Format:</b> {wallet_format}
<b>Example:</b> <code>{wallet_example}</code>

⚠️ <b>IMPORTANT:</b>
• Double-check your address before sending
• Funds sent to wrong address cannot be recovered
{network_warning}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send your wallet address below</i>
"""

                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup(row_width=2)
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")
                back_btn = InlineKeyboardButton("🔙 Back", callback_data="balance")

                markup.add(cancel_btn, back_btn)

                bot.send_message(chat_id, wallet_prompt_text, reply_markup=markup, parse_mode="HTML")

                # Add to withdrawal wallet waiting set
                withdrawal_wallet_waiting.add(chat_id)
                return

        except ValueError:
            # Remove user from withdrawal waiting state since we're showing error
            withdrawal_amount_waiting.discard(chat_id)
            print(f"DEBUG: Removed user {chat_id} from withdrawal_amount_waiting due to invalid input (ValueError). Current state: {withdrawal_amount_waiting}")

            error_text = f"""
❌ <b>INVALID INPUT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>What you sent:</b> "{message.text}"
💡 <b>Expected:</b> A valid number (e.g., 5.5, 10, 25.75)

📊 <b>Valid Examples:</b>
• 5.5 (minimum withdrawal)
• 10.25
• 50
• 100.75

⚠️ <b>Please enter only numbers, no text or special characters</b>
"""
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

            markup.add(retry_btn)
            markup.add(cancel_btn)

            bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
            return

@bot.message_handler(func=lambda message: message.chat.id in swap_from_ca_waiting)
def handle_swap_from_ca_input(message):
    """Handle swap FROM token CA input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Swap FROM CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"
    network_name = "Solana Mainnet" if user_chain == "SOL" else "Ethereum Mainnet"
    token_standard = "SPL" if user_chain == "SOL" else "ERC-20"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_from_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    swap_from_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching FROM token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Shorten address for display
    short_address = contract_address[:6] + '...' + contract_address[-4:]

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Store FROM token info in session
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['swap_from_ca'] = contract_address
    user_sessions[chat_id]['swap_from_name'] = token_name
    user_sessions[chat_id]['swap_from_symbol'] = token_symbol

    # Show FROM token details and ask for TO token
    token_details_text = f"""
✅ <b>FROM TOKEN VERIFIED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>FROM TOKEN DETAILS:</b>

<b>Token Name:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}

<b>Contract Address:</b>
<code>{contract_address}</code>

<b>Short Address:</b> {short_address}
<b>Network:</b> {network_name}
<b>Standard:</b> {token_standard}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>Step 2: Enter the token you want to swap TO</b>

Please enter the contract address of the token you want to receive:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the TO token contract address below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="swap")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to swap_to_ca_waiting set
    swap_to_ca_waiting.add(chat_id)

    bot.send_message(chat_id, token_details_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in swap_to_ca_waiting)
def handle_swap_to_ca_input(message):
    """Handle swap TO token CA input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Swap TO CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_to_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    swap_to_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching TO token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Store TO token info in session
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['swap_to_ca'] = contract_address
    user_sessions[chat_id]['swap_to_name'] = token_name
    user_sessions[chat_id]['swap_to_symbol'] = token_symbol

    # Get FROM token info
    from_ca = user_sessions.get(chat_id, {}).get('swap_from_ca')
    from_name = user_sessions.get(chat_id, {}).get('swap_from_name', 'Unknown')
    from_symbol = user_sessions.get(chat_id, {}).get('swap_from_symbol', 'TOKEN')

    # Show both token details and ask for amount
    swap_details_text = f"""
✅ <b>SWAP DETAILS CONFIRMED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📤 <b>FROM:</b>
<b>Token:</b> {html_escape(from_name)}
<b>Symbol:</b> {html_escape(from_symbol)}
<b>Contract:</b> <code>{from_ca}</code>

⬇️

📥 <b>TO:</b>
<b>Token:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}
<b>Contract:</b> <code>{contract_address}</code>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>How much {from_symbol} do you want to swap?</b>

📝 <b>Instructions:</b>
• Enter the amount of {from_symbol} to swap
• Example: 100, 500, 1000
• Do not include "{from_symbol}" or any text

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send the amount below</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="swap")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
    markup.add(back_btn, cancel_btn)

    # Add user to swap_amount_waiting set
    swap_amount_waiting.add(chat_id)

    bot.send_message(chat_id, swap_details_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in swap_amount_waiting)
def handle_swap_amount_input(message):
    """Handle swap amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 100
• 500
• 1000
• 5000

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_amount_waiting.discard(chat_id)
        return

    # Validate amount
    if amount <= 0:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.2f}

💡 <b>Please enter a valid amount greater than 0</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="swap")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        swap_amount_waiting.discard(chat_id)
        return

    # Valid amount - process swap
    swap_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    from_ca = user_sessions.get(chat_id, {}).get('swap_from_ca')
    from_name = user_sessions.get(chat_id, {}).get('swap_from_name', 'Unknown')
    from_symbol = user_sessions.get(chat_id, {}).get('swap_from_symbol', 'TOKEN')
    to_ca = user_sessions.get(chat_id, {}).get('swap_to_ca')
    to_name = user_sessions.get(chat_id, {}).get('swap_to_name', 'Unknown')
    to_symbol = user_sessions.get(chat_id, {}).get('swap_to_symbol', 'TOKEN')

    success_text = f"""
✅ <b>SWAP ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>SWAP DETAILS:</b>

📤 <b>FROM:</b>
<b>Token:</b> {from_name} ({from_symbol})
<b>Amount:</b> {amount:.2f} {from_symbol}
<b>Contract:</b> <code>{from_ca}</code>

⬇️

📥 <b>TO:</b>
<b>Token:</b> {to_name} ({to_symbol})
<b>Contract:</b> <code>{to_ca}</code>

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>swap_{int(time.time())}</b>

💡 <b>You will receive {to_symbol} tokens once the swap is processed</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Swap order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

    # Clear swap session data
    if chat_id in user_sessions:
        user_sessions[chat_id].pop('swap_from_ca', None)
        user_sessions[chat_id].pop('swap_from_name', None)
        user_sessions[chat_id].pop('swap_from_symbol', None)
        user_sessions[chat_id].pop('swap_to_ca', None)
        user_sessions[chat_id].pop('swap_to_name', None)
        user_sessions[chat_id].pop('swap_to_symbol', None)

@bot.message_handler(func=lambda message: message.chat.id in buy_amount_waiting)
def handle_buy_amount_input(message):
    """Handle buy amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 0.1
• 0.5
• 1.25
• 5

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_buy")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_amount_waiting.discard(chat_id)
        return

    # Validate amount
    from checkbalance import get_user_balance, get_user_chain
    user_balance = get_user_balance(chat_id)
    chain_name = get_user_chain(chat_id) or "ETH"

    if amount <= 0 or amount > user_balance:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {user_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount</b>
• Amount must be greater than 0
• Amount cannot exceed your balance

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_buy")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_amount_waiting.discard(chat_id)
        return

    # Valid amount - process buy
    buy_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    # Process the buy order
    from checkbalance import update_user_balance, get_user_chain
    chain_name = get_user_chain(chat_id) or "ETH"
    new_balance = update_user_balance(chat_id, -amount, f"buy_{token_symbol}_{int(time.time())}")

    success_text = f"""
✅ <b>BUY ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>ORDER DETAILS:</b>
<b>Token:</b> {token_name} ({token_symbol})
<b>Amount Spent:</b> {amount:.4f} {chain_name}
<b>Contract:</b> <code>{token_ca}</code>

💰 <b>YOUR BALANCE:</b>
<b>Remaining {chain_name}:</b> {new_balance:.4f} {chain_name}

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>buy_{int(time.time())}</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Buy order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in sell_amount_waiting)
def handle_sell_amount_input(message):
    """Handle sell amount input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    try:
        amount = float(message.text.strip())
    except ValueError:
        error_text = """
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Please enter a valid number.

📊 <b>Valid Examples:</b>
• 100
• 500
• 1000
• 5000

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        sell_amount_waiting.discard(chat_id)
        return

    # Validate amount
    if amount <= 0:
        error_text = f"""
❌ <b>INVALID AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.2f}

💡 <b>Please enter a valid amount greater than 0</b>

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again</i>
"""
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="trade_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")
        markup.add(retry_btn, cancel_btn)
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        sell_amount_waiting.discard(chat_id)
        return

    # Valid amount - process sell
    sell_amount_waiting.discard(chat_id)

    # Get token info from session
    from user_sessions import user_sessions
    token_ca = user_sessions.get(chat_id, {}).get('trading_token_ca')
    token_name = user_sessions.get(chat_id, {}).get('trading_token_name', 'Unknown Token')
    token_symbol = user_sessions.get(chat_id, {}).get('trading_token_symbol', 'TOKEN')

    success_text = f"""
✅ <b>SELL ORDER PLACED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>ORDER DETAILS:</b>
<b>Token:</b> {token_name} ({token_symbol})
<b>Amount Sold:</b> {amount:.2f} {token_symbol}
<b>Contract:</b> <code>{token_ca}</code>

⏰ <b>ORDER STATUS:</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>Processing...</b>
• Order ID: <b>sell_{int(time.time())}</b>

💡 <b>Estimated ETH Received:</b>
• You will receive ETH once the order is processed
• Check your balance after completion

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Sell order submitted successfully at {time.strftime('%H:%M:%S UTC')}</i>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    balance_btn = InlineKeyboardButton("💳 Check Balance", callback_data="balance")
    markup.add(back_btn, balance_btn)

    bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

@bot.message_handler(func=lambda message: message.chat.id in buy_sell_ca_waiting)
def handle_buy_sell_ca_input(message):
    """Handle buy/sell contract address input"""
    chat_id = message.chat.id
    message_id = message.message_id

    # Prevent duplicate processing
    if message_id in processed_messages:
        print(f"DEBUG: Message {message_id} already processed, skipping")
        return

    # Mark message as processed
    processed_messages.add(message_id)

    # Skip if this is a command
    if message.text and message.text.startswith('/'):
        return

    contract_address = message.text.strip()

    print(f"DEBUG: Buy/Sell CA from user {chat_id}: {contract_address}")

    # Validate address for user's selected chain (ETH or SOL)
    from deposit import is_valid_address_for_chain, get_token_info, get_invalid_ca_error_text
    from checkbalance import get_user_chain

    user_chain = get_user_chain(chat_id) or "ETH"
    network_name = "Solana Mainnet" if user_chain == "SOL" else "Ethereum Mainnet"
    token_standard = "SPL" if user_chain == "SOL" else "ERC-20"

    if not is_valid_address_for_chain(contract_address, user_chain):
        error_text = get_invalid_ca_error_text(user_chain)
        from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="buy_sell")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="mainmenu")

        markup.add(retry_btn, cancel_btn)

        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        buy_sell_ca_waiting.discard(chat_id)
        return

    # Valid address - fetch token info
    buy_sell_ca_waiting.discard(chat_id)

    # Show loading message
    loading_msg = bot.send_message(chat_id, "🔍 <b>Fetching token information...</b>", parse_mode="HTML")

    # Get token information
    token_name, token_symbol = get_token_info(contract_address, user_chain)

    # Delete loading message
    try:
        bot.delete_message(chat_id, loading_msg.message_id)
    except:
        pass

    # Shorten address for display
    short_address = contract_address[:6] + '...' + contract_address[-4:]

    # Import HTML escape
    import html
    def html_escape(text):
        return html.escape(str(text))

    # Show token details and buy/sell options
    token_details_text = f"""
✅ <b>TOKEN VERIFIED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📋 <b>PROJECT DETAILS:</b>

<b>Token Name:</b> {html_escape(token_name)}
<b>Symbol:</b> {html_escape(token_symbol)}

<b>Contract Address:</b>
<code>{contract_address}</code>

<b>Short Address:</b> {short_address}
<b>Network:</b> {network_name}
<b>Standard:</b> {token_standard}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💡 <b>What would you like to do?</b>
"""

    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(row_width=2)

    # Store token info in session for later use
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['trading_token_ca'] = contract_address
    user_sessions[chat_id]['trading_token_name'] = token_name
    user_sessions[chat_id]['trading_token_symbol'] = token_symbol

    buy_btn = InlineKeyboardButton(f"💰 Buy {token_symbol}", callback_data="trade_buy")
    sell_btn = InlineKeyboardButton(f"💸 Sell {token_symbol}", callback_data="trade_sell")
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")

    markup.add(buy_btn, sell_btn)
    markup.add(back_btn)

    bot.send_message(chat_id, token_details_text, reply_markup=markup, parse_mode="HTML")

# NOTE: Duplicate handle_withdrawal_wallet_address was removed - the main handler is defined earlier in this file

# OLD CATCH-ALL HANDLER - DISABLED
# This is now handled by handle_user_input above
# @bot.message_handler(func=lambda message: not message.text.startswith('/') and message.chat.id != group_chat_id)
def handle_contract_address_or_tx_OLD_DISABLED(message):
    """THIS FUNCTION IS DISABLED - DO NOT USE"""
    # Keeping it here in case we need to reference the TX hash logic
    chat_id = message.chat.id
    message_id = message.message_id

    print(f"DEBUG [handle_contract_address_or_tx]: ########## OLD HANDLER - SHOULD NOT TRIGGER ##########")
    return  # Exit immediately

    # Skip if message already processed
    if message_id in processed_messages:
        print(f"DEBUG [handle_contract_address_or_tx]: Message {message_id} already processed, skipping")
        return

    # Skip if user is in deposit amount waiting state (let deposit_amount_waiting handler process it)
    if chat_id in deposit_amount_waiting:
        print(f"DEBUG [handle_contract_address_or_tx]: SKIPPING - User {chat_id} is in deposit_amount_waiting")
        return

    # Skip if user is in withdrawal amount waiting state (let withdrawal_amount_waiting handler process it)
    if chat_id in withdrawal_amount_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in withdrawal_amount_waiting")
        return

    # Skip if user is in withdrawal wallet waiting state (let withdrawal_wallet_waiting handler process it)
    if chat_id in withdrawal_wallet_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in withdrawal_wallet_waiting")
        return

    # Skip if user is in buy/sell CA waiting state (let buy_sell_ca_waiting handler process it)
    if chat_id in buy_sell_ca_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in buy_sell_ca_waiting")
        return

    # Skip if user is in buy amount waiting state (let buy_amount_waiting handler process it)
    if chat_id in buy_amount_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in buy_amount_waiting")
        return

    # Skip if user is in sell amount waiting state (let sell_amount_waiting handler process it)
    if chat_id in sell_amount_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in sell_amount_waiting")
        return

    # Skip if user is in swap FROM CA waiting state (let swap_from_ca_waiting handler process it)
    if chat_id in swap_from_ca_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in swap_from_ca_waiting")
        return

    # Skip if user is in swap TO CA waiting state (let swap_to_ca_waiting handler process it)
    if chat_id in swap_to_ca_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in swap_to_ca_waiting")
        return

    # Skip if user is in swap amount waiting state (let swap_amount_waiting handler process it)
    if chat_id in swap_amount_waiting:
        print(f"DEBUG: Skipping handle_contract_address_or_tx for user {chat_id} - they are in swap_amount_waiting")
        return

    # Import required functions
    from checkbalance import get_incomplete_orders
    from bot_interations import send_payment_verification_to_group
    import time
    incomplete_orders = get_incomplete_orders(chat_id)
    if incomplete_orders and is_valid_tx_hash(message.text.strip()):
        tx_hash = message.text.strip()
        # Get the most recent incomplete order
        latest_order = incomplete_orders[-1]
        amount = latest_order.get('price', 0)
        order_type = latest_order.get('order_type', 'deposit')

        # Check if this is a token deposit
        if order_type.startswith('token_deposit:'):
            # Extract info from order_type (format: "token_deposit:0x123...:TokenName:SYMBOL")
            parts = order_type.split(':')
            if len(parts) >= 4:
                contract_address = parts[1]
                token_name = parts[2]
                token_symbol = parts[3]
                short_address = contract_address[:6] + '...' + contract_address[-4:]
                deposit_description = f"{token_symbol} tokens ({short_address})"
                deposit_type = f"{token_name} ({token_symbol}) Deposit"
            else:
                # Fallback for old format
                contract_address = order_type.replace('token_deposit:', '').split(':')[0]
                short_address = contract_address[:6] + '...' + contract_address[-4:]
                deposit_description = f"tokens ({short_address})"
                deposit_type = f"Token Deposit ({short_address})"
        else:
            from checkbalance import get_user_chain
            chain_name = get_user_chain(chat_id) or "ETH"
            deposit_description = f"{amount:.4f} {chain_name}"
            deposit_type = f"{chain_name} Deposit"

        # Send to admin group for verification instead of auto-confirming
        user = message.from_user.username or message.from_user.id
        send_payment_verification_to_group(user, deposit_description, deposit_type, tx_hash, user_chat_id=chat_id)

        # Remove the incomplete order since it's now pending admin approval
        from checkbalance import remove_incomplete_order
        remove_incomplete_order(chat_id, len(incomplete_orders) - 1)

        # Also remove user from deposit waiting state if they're still in it
        deposit_amount_waiting.discard(chat_id)
        print(f"DEBUG: Removed user {chat_id} from deposit_amount_waiting after successful TX hash submission. Current state: {deposit_amount_waiting}")

        # Notify user that deposit is pending admin approval
        bot.send_message(chat_id,
            f"✅ <b>tx hash received successfully, please wait while i confirm this immediately</b>\n\n"
            f"⏱️ <b>time may take up to a minute depending on network congestions</b>",
            parse_mode="HTML"
        )
        return

    if chat_id in tx_hash_waiting:
        tx_hash = message.text.strip()
        if is_valid_tx_hash(tx_hash):
            waiting_data = tx_hash_waiting[chat_id]
            price = waiting_data['price']
            ca = waiting_data['ca']
            user = message.from_user.username or message.from_user.id
            send_payment_verification_to_group(user, price, ca, tx_hash, user_chat_id=chat_id)
            bot.send_message(chat_id, "✅ <b>tx hash received successfully, please wait while i confirm this immediately</b>\n\n⏱️ <b>time may take up to a minute depending on network congestions</b>", parse_mode="HTML")
            tx_hash_waiting.pop(chat_id, None)
        else:
            # Invalid tx hash - show retry options
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                InlineKeyboardButton("🔄 Retry", callback_data="tx_retry"),
                InlineKeyboardButton("❌ Cancel", callback_data="tx_cancel")
            )
            bot.send_message(chat_id, "❌ <b>Invalid Transaction Hash</b>\nPlease send a valid Ethereum or Solana transaction hash.", reply_markup=markup)
        return

    # Old CA input handler removed (volume/bump system)
    # CA input for Buy/Sell/Swap is handled in their own handlers


@bot.message_handler(content_types=['photo'])
def handle_photo(message):
    """Handle photo uploads - currently not used in Meta Solana Trade Bot"""
    chat_id = message.chat.id
    bot.send_message(chat_id, "❌ Image uploads are not currently supported.")

# Store users waiting for custom withdrawal amounts
custom_withdrawal_waiting = set()

@bot.message_handler(func=lambda message: message.chat.id in custom_withdrawal_waiting)
def handle_custom_withdrawal(message):
    """Handle custom withdrawal amounts when user is in withdrawal mode"""
    chat_id = message.chat.id

    if message.text:
        # Handle cancel command
        if message.text.lower() in ['/cancel', 'cancel', 'back']:
            custom_withdrawal_waiting.discard(chat_id)

            # Delete the message that triggered this handler and show balance menu
            try:
                bot.delete_message(chat_id, message.message_id)
            except:
                pass

            # Create a fake call object to show balance menu
            from telebot.types import CallbackQuery
            fake_call = type('obj', (object,), {
                'message': message,
                'from_user': message.from_user,
                'data': 'balance'
            })()
            from checkbalance import show_balance_menu
            show_balance_menu(fake_call)
            return

        try:
            amount = float(message.text)
            if 0.01 <= amount <= 100:  # Reasonable withdrawal range
                # Check if user has sufficient balance
                from checkbalance import get_user_balance, update_user_balance

                current_balance = get_user_balance(chat_id)

                # Ensure balance is a number
                if not isinstance(current_balance, (int, float)):
                    current_balance = 0.0

                if current_balance >= amount:
                    # Process withdrawal
                    from checkbalance import get_user_chain
                    chain_name = get_user_chain(chat_id) or "ETH"
                    new_balance = update_user_balance(chat_id, -amount, f"withdraw_custom_{int(time.time())}")

                    withdrawal_text = f"""
✅ <b>WITHDRAWAL PROCESSED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>WITHDRAWAL DETAILS</b>
• Amount Withdrawn: <b>{amount:.4f} {chain_name}</b>
• Remaining Balance: <b>{new_balance:.4f} {chain_name}</b>
• Transaction ID: <b>withdraw_custom_{int(time.time())}</b>

⏰ <b>PROCESSING TIME</b>
• Status: <b>🟡 Pending</b>
• Estimated: <b>24 hours</b>
• You'll be notified when completed

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Withdrawal request submitted at {time.strftime('%H:%M:%S UTC')}</i>
"""

                    markup = InlineKeyboardMarkup()
                    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
                    refresh_btn = InlineKeyboardButton("🔄 Refresh", callback_data="balance")

                    markup.add(back_btn, refresh_btn)

                    bot.send_message(chat_id, withdrawal_text, reply_markup=markup, parse_mode="HTML")
                    custom_withdrawal_waiting.discard(chat_id)
                    return
                else:
                    from checkbalance import get_user_chain
                    chain_name = get_user_chain(chat_id) or "ETH"
                    error_text = f"""
❌ <b>INSUFFICIENT BALANCE</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Requested:</b> {amount:.4f} {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}
📉 <b>Shortfall:</b> {amount - current_balance:.4f} {chain_name}

💡 <b>Please enter an amount within your available balance</b>
"""
                    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                    markup = InlineKeyboardMarkup()
                    retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                    markup.add(retry_btn)
                    markup.add(cancel_btn)

                    bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                    return
            else:
                from checkbalance import get_user_chain
                chain_name = get_user_chain(chat_id) or "ETH"
                error_text = f"""
❌ <b>INVALID WITHDRAWAL AMOUNT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>Amount Entered:</b> {amount:.4f} {chain_name}
📊 <b>Valid Range:</b> 0.01 - 100 {chain_name}
💳 <b>Your Balance:</b> {current_balance:.4f} {chain_name}

💡 <b>Please enter a valid amount between 0.01 and 100 {chain_name}</b>
"""
                from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
                markup = InlineKeyboardMarkup()
                retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
                cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

                markup.add(retry_btn)
                markup.add(cancel_btn)

                bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
                return
        except ValueError:
            error_text = f"""
❌ <b>INVALID INPUT</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📝 <b>What you sent:</b> "{message.text}"
💡 <b>Expected:</b> A valid number (e.g., 5.5, 10, 25.75)

📊 <b>Valid Examples:</b>
• 5.5 (minimum withdrawal)
• 10.25
• 50
• 100.75

⚠️ <b>Please enter only numbers, no text or special characters</b>
"""
            from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
            markup = InlineKeyboardMarkup()
            retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="balance_withdraw")
            cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")

            markup.add(retry_btn)
            markup.add(cancel_btn)

            bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
            return

app = Flask(__name__)


def _webhook_path():
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("Missing TELEGRAM_WEBHOOK_SECRET environment variable.")
    return f"/webhook/{secret}"


@app.get("/")
def health_check():
    return {"status": "ok", "mode": "webhook"}


@app.post("/webhook/<secret>")
def telegram_webhook(secret):
    if secret != os.environ.get("TELEGRAM_WEBHOOK_SECRET"):
        abort(403)

    if not request.headers.get("content-type", "").startswith("application/json"):
        abort(403)

    update = telebot.types.Update.de_json(request.get_data().decode("utf-8"))
    bot.process_new_updates([update])
    return "", 200


def configure_webhook():
    webhook_base_url = os.environ.get("WEBHOOK_URL", "").rstrip("/")
    if not webhook_base_url:
        raise RuntimeError("Missing WEBHOOK_URL environment variable, for example https://onrender.com.")

    webhook_url = f"{webhook_base_url}{_webhook_path()}"
    bot.remove_webhook()
    bot.set_webhook(url=webhook_url)
    print(f"Webhook configured: {webhook_url}")


if __name__ == "__main__":
    default_lock_file = "/tmp/nero-bot.lock" if os.name != "nt" else "bot.lock"
    bot_lock = BotLock(os.environ.get("BOT_LOCK_FILE", default_lock_file))

    if not bot_lock.acquire():
        print("Exiting...")
        sys.exit(1)

    try:
        # Configure and activate the webhook with Telegram
        configure_webhook()
        
        # Pull the dynamic port Render requires, defaulting to 10000 locally
        port = int(os.environ.get("PORT", 10000))
        
        # Start the Flask server to listen for incoming Telegram traffic
        print(f"Starting Flask server on port {port}...")
        app.run(host="0.0.0.0", port=port)
        
    except KeyboardInterrupt:
        print("Bot stopped by user")
    except Exception as e:
        import traceback
        print(f"Bot error: {e}")
        print("Full traceback:")
        traceback.print_exc()
    finally:
        bot_lock.release()
        print("Bot stopped")
