from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from bot_instance import bot
from text_utils import code_wrap, html_escape
from user_sessions import set_user_ca, get_user_ca
from deposit import is_valid_eth_address, is_valid_sol_address
from token_lookup import resolve_token

# Track users waiting for CA input
ca_waiting_users = {}

def is_valid_ca(addr):
    """Validate an Ethereum or Solana token address."""
    return is_valid_eth_address(addr) or is_valid_sol_address(addr)


def _lookup_project(ca):
    """Return display fields for any supported token, listed on a DEX or not."""
    chain_code = "ETH" if is_valid_eth_address(ca) else "SOL"
    token = resolve_token(ca, chain_code)
    chain = "ethereum" if chain_code == "ETH" else "solana"
    if token.project_url:
        project_link = token.project_url
    elif token.source == "Pump.fun":
        project_link = f"https://pump.fun/coin/{ca}"
    elif chain_code == "ETH":
        project_link = f"https://etherscan.io/token/{ca}"
    else:
        project_link = f"https://solscan.io/token/{ca}"
    return (
        chain,
        token.name,
        token.symbol,
        _format_currency(token.price_usd, 6),
        _format_currency(token.market_cap),
        _format_currency(token.volume_24h),
        _format_currency(token.liquidity_usd),
        token.source,
        project_link,
    )


def _format_currency(value, decimals=0):
    if value in (None, "", "N/A"):
        return "N/A"
    try:
        return f"${float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return "N/A"

def send_ca_prompt(chat_id, price, source="general"):
    """Send CA input prompt with cancel button"""
    
    # Customize message based on source
    if source == "startbump":
        text = (
            f"🟢Ordering {price} Bump Boost…..\n\n"
            f"📄 <b>Enter Contract Address (CA)</b>\n"
            f"Please enter the Contract Address (CA) of your project:"
        )
    elif source == "volume":
        text = (
            f"🟢Ordering {price} volumeBoost…..\n\n"
            f"📄 <b>Enter Contract Address (CA)</b>\n"
            f"Please enter the Contract Address (CA) of your project:"
        )
    elif source in ["eth_trending", "sol_trending", "pumpfun_trending"]:
        text = (
            f"🟢Ordering {price} Trending Boost…..\n\n"
            f"📄 <b>Enter Contract Address (CA)</b>\n"
            f"Please enter the Contract Address (CA) of your project:"
        )
    else:
        text = (
            f"📄 <b>Enter Contract Address (CA)</b>\n\n"
            f"You selected {code_wrap(str(price))}.\n\n"
            f"Please enter the contract address of your project below."
        )

    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("❌ Cancel", callback_data=f"ca_cancel_{source}"))

    bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

    # Mark user as waiting for CA input
    ca_waiting_users[chat_id] = {
        'price': price,
        'source': source,
        'attempts': 0
    }

def handle_ca_input(message, send_payment_instructions, temp_ca_info=None):
    """Handle CA input with validation and retry logic"""
    chat_id = message.chat.id

    # Check if user is waiting for CA input
    if chat_id not in ca_waiting_users:
        return False

    ca_data = ca_waiting_users[chat_id]
    price = ca_data['price']
    source = ca_data['source']
    attempts = ca_data['attempts']

    ca = message.text.strip()

    # Validate CA
    if not is_valid_ca(ca):
        attempts += 1
        ca_data['attempts'] = attempts

        # Send retry message with buttons
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("🔄 Try Again", callback_data=f"ca_retry_{source}"),
            InlineKeyboardButton("❌ Cancel", callback_data=f"ca_cancel_{source}")
        )

        bot.send_message(
            chat_id,
            "❌ <b>Invalid Contract Address</b>\nPlease try again.",
            reply_markup=markup
        )

        # Remove user from waiting state
        ca_waiting_users.pop(chat_id, None)
        return True

    # Valid CA - remove from waiting state
    ca_waiting_users.pop(chat_id, None)

    # Set user CA
    set_user_ca(chat_id, ca)

    # Handle different sources
    if source == "volume":
        handle_volume_ca_validation(message, ca, price, temp_ca_info)
    elif source in ["sol_trending", "eth_trending", "pumpfun_trending"]:
        handle_trending_ca_validation(message, ca, price, source)
    else:
        handle_general_ca_validation(message, ca, price, send_payment_instructions, temp_ca_info)

    return True

def handle_volume_ca_validation(message, ca, price, temp_ca_info):
    """Handle CA validation for volume packages"""
    chat_id = message.chat.id




    # send to group

    user = message.from_user.username or message.from_user.id

    # Send CA to group with reply/close buttons
    from bot_interations import broadcast_to_admin_groups
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

    group_text = (
        f"NEW CA SUBMISSION\n"
        f"User: @{user} (ID: {chat_id})\n"
        f"CA: {code_wrap(ca)}\n"
    )
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("reply", callback_data=f"group_reply_{chat_id}"),
        InlineKeyboardButton("close", callback_data=f"group_close_{chat_id}")
    )
    broadcast_to_admin_groups(group_text, reply_markup=markup, parse_mode=None, map_reply_user_id=chat_id)

    (chain, name, symbol, price_usd, market_cap, volume_24h, liquidity,
     dex_id, project_link) = _lookup_project(ca)

    # Always store in temp_ca_info and show confirmation
    if temp_ca_info is not None:
        temp_ca_info[chat_id] = {
            'ca': ca,
            'chain': chain,
            'name': name,
            'symbol': symbol,
            'price': price
        }

    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("✅ Confirm", callback_data="vol_ca_confirm"),
        InlineKeyboardButton("🔙 Back", callback_data="vol_back_ca")
    )

    # Check if token was found on DexScreener
    if name == 'Unknown Token' and symbol == 'UNKNOWN':
        text = f"""
⚠️ <b>Project Details</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: Unknown Token
• Symbol: UNKNOWN
• Status: Metadata was not available from any provider

The address has a valid format, but its metadata could not be fetched. You can still proceed with the order.
"""
    else:
        text = f"""
📄 <b>Project Details Found!</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: {html_escape(name)}
• Symbol: {html_escape(symbol)} 
• Price: {price_usd}
• Market Cap: {market_cap}
• 24h Volume: {volume_24h}
• Liquidity: {liquidity}
• Source: {html_escape(dex_id)}
• Chain: {html_escape(chain)}

🔗 <b>View token:</b> <a href="{project_link}">Click Here</a>

Please confirm these project details are correct before proceeding.
"""
    
    # Send image with caption
    image_url = 'https://github.com/raccityy/SMARTUPLOADFORIMAGEGROUP/blob/main/details.jpg?raw=true'
    try:
        bot.send_photo(chat_id, image_url, caption=text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_trending_ca_validation(message, ca, price, source):
    """Handle CA validation for trending packages"""
    chat_id = message.chat.id
    user = message.from_user.username or message.from_user.id

    # Send CA to group with reply/close buttons
    from bot_interations import broadcast_to_admin_groups
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

    group_text = (
        f"NEW CA SUBMISSION\n"
        f"User: @{user} (ID: {chat_id})\n"
        f"CA: {code_wrap(ca)}\n"
        f"Source: {html_escape(source)}"
    )
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("reply", callback_data=f"group_reply_{chat_id}"),
        InlineKeyboardButton("close", callback_data=f"group_close_{chat_id}")
    )
    broadcast_to_admin_groups(group_text, reply_markup=markup, parse_mode=None, map_reply_user_id=chat_id)

    (chain, name, symbol, price_usd, market_cap, volume_24h, liquidity,
     dex_id, project_link) = _lookup_project(ca)

    # Show confirmation message with token details
    markup = InlineKeyboardMarkup()
    if source == "eth_trending":
        markup.add(
            InlineKeyboardButton("✅ Confirm", callback_data="eth_ca_confirm"),
            InlineKeyboardButton("🔙 Back", callback_data="eth_back_ca")
        )
    elif source == "sol_trending":
        markup.add(
            InlineKeyboardButton("✅ Confirm", callback_data="sol_ca_confirm"),
            InlineKeyboardButton("🔙 Back", callback_data="sol_back_ca")
        )
    elif source == "pumpfun_trending":
        markup.add(
            InlineKeyboardButton("✅ Confirm", callback_data="pumpfun_ca_confirm"),
            InlineKeyboardButton("🔙 Back", callback_data="pumpfun_back_ca")
        )

    # Check if token was found on DexScreener
    if name == 'Unknown Token' and symbol == 'UNKNOWN':
        text = f"""
⚠️ <b>Project Details</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: Unknown Token
• Symbol: UNKNOWN
• Status: Metadata was not available from any provider

The address has a valid format, but its metadata could not be fetched. You can still proceed with the order.
"""
    else:
        text = f"""
📄 <b>Project Details Found!</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: {html_escape(name)}
• Symbol: {html_escape(symbol)} 
• Price: {price_usd}
• Market Cap: {market_cap}
• 24h Volume: {volume_24h}
• Liquidity: {liquidity}
• Source: {html_escape(dex_id)}
• Chain: {html_escape(chain)}

🔗 <b>View token:</b> <a href="{project_link}">Click Here</a>

Please confirm these project details are correct before proceeding.
"""
    
    # Send image with caption
    image_url = 'https://github.com/raccityy/SMARTUPLOADFORIMAGEGROUP/blob/main/details.jpg?raw=true'
    try:
        bot.send_photo(chat_id, image_url, caption=text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_general_ca_validation(message, ca, price, send_payment_instructions, temp_ca_info=None):
    """Handle CA validation for general packages"""
    chat_id = message.chat.id
    user = message.from_user.username or message.from_user.id

    # Send CA to group with reply/close buttons
    from bot_interations import broadcast_to_admin_groups
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

    group_text = (
        f"NEW CA SUBMISSION\n"
        f"User: @{user} (ID: {chat_id})\n"
        f"CA: {code_wrap(ca)}"
    )
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("reply", callback_data=f"group_reply_{chat_id}"),
        InlineKeyboardButton("close", callback_data=f"group_close_{chat_id}")
    )
    broadcast_to_admin_groups(group_text, reply_markup=markup, parse_mode=None, map_reply_user_id=chat_id)

    (chain, name, symbol, price_usd, market_cap, volume_24h, liquidity,
     dex_id, project_link) = _lookup_project(ca)

    # Always store in temp_ca_info and show confirmation
    if temp_ca_info is not None:
        temp_ca_info[chat_id] = {
            'ca': ca,
            'chain': chain,
            'name': name,
            'symbol': symbol,
            'price': price
        }

    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton("✅ Confirm", callback_data="ca_confirm"),
        InlineKeyboardButton("🔙 Back", callback_data="back_ca")
    )

    # Check if token was found on DexScreener
    if name == 'Unknown Token' and symbol == 'UNKNOWN':
        text = f"""
⚠️ <b>Project Details</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: Unknown Token
• Symbol: UNKNOWN
• Status: Metadata was not available from any provider

The address has a valid format, but its metadata could not be fetched. You can still proceed with the order.
"""
    else:
        text = f"""
📄 <b>Project Details Found!</b>

✅ <b>Contract Address:</b> {code_wrap(ca)}

📊 <b>Token Information:</b>
• Name: {html_escape(name)}
• Symbol: {html_escape(symbol)} 
• Price: {price_usd}
• Market Cap: {market_cap}
• 24h Volume: {volume_24h}
• Liquidity: {liquidity}
• Source: {html_escape(dex_id)}
• Chain: {html_escape(chain)}

🔗 <b>View token:</b> <a href="{project_link}">Click Here</a>

Please confirm these project details are correct before proceeding.
"""
    
    # Send image with caption
    image_url = 'https://github.com/raccityy/SMARTUPLOADFORIMAGEGROUP/blob/main/details.jpg?raw=true'
    try:
        bot.send_photo(chat_id, image_url, caption=text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_ca_callback(call):
    """Handle CA-related callbacks (cancel, retry)"""
    chat_id = call.message.chat.id
    data = call.data

    if data.startswith("ca_cancel_"):
        source = data.split("ca_cancel_")[1]
        ca_waiting_users.pop(chat_id, None)

        # Send user back to appropriate menu
        from menu import start_message
        try:
            bot.delete_message(chat_id, call.message.message_id)
        except:
            pass
        start_message(call.message, user_id=call.from_user.id)

    elif data.startswith("ca_retry_"):
        source = data.split("ca_retry_")[1]

        # Get the price from the waiting data
        if chat_id in ca_waiting_users:
            price = ca_waiting_users[chat_id]['price']
            send_ca_prompt(chat_id, price, source)

        try:
            bot.delete_message(chat_id, call.message.message_id)
        except:
            pass

def is_user_waiting_for_ca(chat_id):
    """Check if user is waiting for CA input"""
    return chat_id in ca_waiting_users