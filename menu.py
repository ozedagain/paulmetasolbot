# import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from bot_instance import bot
import requests
from checkbalance import get_user_chain
from images_loaded import send_section_message

def get_eth_price():
    """Fetch live ETH price from CoinGecko API"""
    try:
        # Using WETH/USDC pair on Uniswap V3
        response = requests.get(
            "https://api.dexscreener.com/latest/dex/pairs/ethereum/0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
            timeout=5
        )
        if response.status_code == 200:
            data = response.json()
            price_str = data.get('pair', {}).get('priceUsd')
            if price_str:
                return f"${float(price_str):,.2f}"
        else:
            return "$1,881.60"  # Fallback price on error
    except Exception as e:
        print(f"⚠️ Failed to fetch ETH price: {e}")
        return "$1,881.60"  # Fallback price

def get_sol_price():
    """Fetch live SOL price from CoinGecko API"""
    try:
        # Using SOL/USDC pair on Raydium
        response = requests.get(
            "https://api.dexscreener.com/latest/dex/pairs/solana/8U9y1R4CEd3jCoa51h3dD1D8YmZc3h5P8Jj5j5j5j5j5", # USDC/SOL on Raydium
            timeout=5
        )
        if response.status_code == 200:
            data = response.json()
            price_str = data.get('pair', {}).get('priceUsd')
            if price_str:
                return f"${float(price_str):,.2f}"
        else:
            return "$76.10"  # Fallback price on error
    except Exception as e:
        print(f"⚠️ Failed to fetch SOL price: {e}")
        return "$76.10"  # Fallback price

def start_message(message, user_id=None, image_section=None):
    """
    Show main menu with chain-specific information.
    
    Args:
        message: Message object (from command or callback)
        user_id: Optional user_id override (useful when called from callbacks)
    """
    chat_id = message.chat.id
    # Use provided user_id or get from message
    if user_id is None:
        user_id = message.from_user.id

    # Get user's selected chain
    selected_chain = get_user_chain(user_id)
    print(f"DEBUG [start_message]: User {user_id} (chat {chat_id}) selected_chain = {selected_chain} (type: {type(selected_chain)})")
    
    # Normalize chain for comparison
    chain_normalized = str(selected_chain).upper().strip() if selected_chain else "ETH"
    print(f"DEBUG [start_message]: Normalized chain = '{chain_normalized}'")
    
    # Get chain-specific price
    if chain_normalized == 'SOL':
        chain_name = "Solana"
        chain_emoji = "🟣"
        price = get_sol_price()
        price_text = f"💰 <b>SOL price {price}</b>"
        print(f"DEBUG [start_message]: Using SOL chain for user {user_id}")
    else:  # Default to ETH
        chain_name = "Ethereum"
        chain_emoji = "🔵"
        price = get_eth_price()
        price_text = f"💰 <b>ETH price {price}</b>"
        print(f"DEBUG [start_message]: Using ETH chain (default) for user {user_id}, selected_chain was: {selected_chain}, normalized: {chain_normalized}")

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
    
    # Row 1: Buy & Sell, Swap
    buy_sell = InlineKeyboardButton("✨ Buy & Sell", callback_data="buy_sell")
    swap = InlineKeyboardButton("🔁 Swap", callback_data="swap")
    markup.add(buy_sell, swap)
    
    # Row 2: Wallet, Security
    wallet = InlineKeyboardButton("💳 Wallet", callback_data="balance")
    security = InlineKeyboardButton("🛡 Security", callback_data="security")
    markup.add(wallet, security)
    
    # Row 3: Connect Wallet, Change Chain
    connect_wallet = InlineKeyboardButton("💳 Connect Wallet", callback_data="connect_wallet")
    change_chain = InlineKeyboardButton(f"{chain_emoji} Change Chain", callback_data="change_chain")
    markup.add(connect_wallet)

    # Row 4: Refresh Price
    # refresh_button = InlineKeyboardButton(f"🔄 Refresh Price", callback_data=f"refresh_price_{chain_normalized}")
    markup.add(change_chain) # Keep change chain on its own row for now
    # markup.add(refresh_button)

    try:
        if image_section:
            send_section_message(bot, chat_id, image_section, text, reply_markup=markup)
        else:
            send_section_message(bot, chat_id, "main_menu", text, reply_markup=markup)
        print(f"✅ Main menu image/message sent successfully to chat {chat_id} with {chain_normalized} price: {price}")
    except Exception as e:
        print(f"❌ Failed to send main menu image/message to chat {chat_id}: {e}")
