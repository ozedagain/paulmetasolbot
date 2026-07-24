from bot_instance import bot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from text_utils import code_wrap, html_escape
import re
import requests

# Track users waiting for token contract address input
token_contract_waiting = set()

# Track users waiting for token amount input
token_amount_waiting = {}

def is_valid_eth_address(address):
    """Validate Ethereum contract address format"""
    # Check if it starts with 0x and has 40 hex characters
    pattern = r'^0x[a-fA-F0-9]{40}$'
    return bool(re.match(pattern, address))

def is_valid_sol_address(address):
    """Validate Solana address format (Base58 encoded, typically 32-44 characters)"""
    # Solana addresses are Base58 encoded
    # They typically range from 32 to 44 characters
    # Base58 characters: 123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz
    if not address or len(address) < 32 or len(address) > 44:
        return False
    # Check if it contains only Base58 characters
    base58_chars = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    return all(c in base58_chars for c in address)

def is_valid_address_for_chain(address, chain):
    """Validate address format based on chain"""
    if chain == "SOL":
        return is_valid_sol_address(address)
    else:  # ETH
        return is_valid_eth_address(address)

def get_token_info(contract_address, chain="ETH"):
    """Fetch token name and symbol for ETH or SOL via DexScreener (with ETH API fallbacks)."""
    chain = (chain or "ETH").upper()
    want_chain = "solana" if chain == "SOL" else "ethereum"

    # DexScreener works for both Ethereum and Solana tokens
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{contract_address}"
        response = requests.get(url, timeout=5)
        if response.status_code == 200:
            pairs = response.json().get("pairs") or []
            preferred = None
            for pair in pairs:
                if pair.get("chainId") == want_chain:
                    preferred = pair
                    break
            if not preferred and pairs:
                preferred = pairs[0]
            if preferred:
                base = preferred.get("baseToken", {}) or {}
                quote = preferred.get("quoteToken", {}) or {}
                ca = contract_address
                if chain == "SOL":
                    if base.get("address") == ca:
                        return base.get("name", "Unknown Token"), base.get("symbol", "UNKNOWN")
                    if quote.get("address") == ca:
                        return quote.get("name", "Unknown Token"), quote.get("symbol", "UNKNOWN")
                else:
                    ca_lower = ca.lower()
                    if (base.get("address") or "").lower() == ca_lower:
                        return base.get("name", "Unknown Token"), base.get("symbol", "UNKNOWN")
                    if (quote.get("address") or "").lower() == ca_lower:
                        return quote.get("name", "Unknown Token"), quote.get("symbol", "UNKNOWN")
                return base.get("name", "Unknown Token"), base.get("symbol", "UNKNOWN")
    except Exception as e:
        print(f"Error fetching from DexScreener: {e}")

    if chain == "SOL":
        return "Unknown Token", "UNKNOWN"

    # ETH fallbacks
    try:
        url = f"https://api.etherscan.io/api?module=token&action=tokeninfo&contractaddress={contract_address}"
        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            data = response.json()
            if data.get('status') == '1' and data.get('result'):
                result = data['result'][0] if isinstance(data['result'], list) else data['result']
                token_name = result.get('tokenName', 'Unknown Token')
                token_symbol = result.get('symbol', 'UNKNOWN')
                return token_name, token_symbol
    except Exception as e:
        print(f"Error fetching token info: {e}")

    try:
        url = f"https://api.coingecko.com/api/v3/coins/ethereum/contract/{contract_address}"
        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            data = response.json()
            token_name = data.get('name', 'Unknown Token')
            token_symbol = data.get('symbol', 'UNKNOWN').upper()
            return token_name, token_symbol
    except Exception as e:
        print(f"Error fetching from CoinGecko: {e}")

    return "Unknown Token", "UNKNOWN"


def get_invalid_ca_error_text(chain="ETH"):
    """Chain-specific invalid contract address error text."""
    if (chain or "ETH").upper() == "SOL":
        return """
❌ <b>INVALID CONTRACT ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

The address you entered is not a valid Solana (SPL) token address.

✅ <b>Valid Format:</b>
• Base58 encoded address
• Typically 32–44 characters
• No 0x prefix

<b>Example:</b>
EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again with a valid Solana address</i>
"""
    return """
❌ <b>INVALID CONTRACT ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

The address you entered is not valid.

✅ <b>Valid Format:</b>
• Must start with 0x
• Must have exactly 42 characters total
• Only hexadecimal characters (0-9, a-f, A-F)

<b>Example:</b>
0xdAC17F958D2ee523a2206206994597C13D831ec7

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again with a valid address</i>
"""

def handle_deposit(call):
    """Show deposit options menu - chain-specific native token or Tokens"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    # Get user's selected chain
    from checkbalance import get_user_chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    # Set chain-specific text
    if user_chain == "SOL":
        chain_name = "SOL"
        chain_emoji = "🟣"
        chain_full = "Solana"
        token_standard = "SPL"
        native_desc = "Native Solana"
    else:  # ETH
        chain_name = "ETH"
        chain_emoji = "🔵"
        chain_full = "Ethereum"
        token_standard = "ERC-20"
        native_desc = "Native Ethereum"
    
    # Clear all waiting states before showing deposit menu
    from main import clear_all_waiting_states
    clear_all_waiting_states(user_id)
    
    text = f"""
💳 <b>DEPOSIT FUNDS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}

Choose what you'd like to deposit:

{chain_emoji} <b>Deposit {chain_name}</b>
• {native_desc}
• Instant deposits
• No token approval needed

🪙 <b>Deposit Tokens</b>
• {token_standard} tokens (USDT, USDC, DAI, etc.)
• Wide range of supported tokens
• Secure token transfers

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>All your funds are safe with us</i>
"""
    
    markup = InlineKeyboardMarkup(row_width=2)
    
    # Main deposit options - chain-specific button text
    native_btn = InlineKeyboardButton(f"{chain_emoji} Deposit {chain_name}", callback_data="deposit_eth")
    tokens_btn = InlineKeyboardButton("🪙 Deposit Tokens", callback_data="deposit_tokens")
    
    markup.add(native_btn, tokens_btn)
    
    # Navigation buttons
    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
    menu_btn = InlineKeyboardButton("🏠 Main Menu", callback_data="mainmenu")
    
    markup.add(back_btn, menu_btn)
    
    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, 
                            reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def handle_deposit_eth(call):
    """Handle native token deposit (ETH or SOL based on user's chain)"""
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    from checkbalance import get_user_chain
    
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    # Set chain-specific text
    if user_chain == "SOL":
        chain_name = "SOL"
        chain_emoji = "🟣"
        chain_full = "Solana"
    else:
        chain_name = "ETH"
        chain_emoji = "🔵"
        chain_full = "Ethereum"
    
    print(f"DEBUG [handle_deposit_{chain_name}]: Called for user {user_id} (chat_id: {chat_id})")
    
    # Clear all waiting states before starting deposit flow
    from main import clear_all_waiting_states
    clear_all_waiting_states(user_id)
    print(f"DEBUG [handle_deposit_{chain_name}]: Cleared all waiting states for user {user_id}")
    
    # Set chain-specific examples
    if user_chain == "SOL":
        examples = "0.1, 0.5, 1.0, 2.5, 5.0"
    else:  # ETH
        examples = "0.1, 0.5, 1.0, 2.5, 5.0"
    
    text = f"""
{chain_emoji} <b>DEPOSIT {chain_name}</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

How much {chain_name} would you like to deposit?

📝 <b>Instructions:</b>
• Send only the number (e.g., {examples})
• Do not include "{chain_name}" or any text
• You'll receive a {chain_full} wallet address after

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please enter the amount below</i>
"""
    
    markup = InlineKeyboardMarkup(row_width=2)
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="deposit")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit")
    markup.add(back_btn, cancel_btn)
    
    # Set user state for the new state-based routing system
    from user_sessions import set_user_state
    set_user_state(chat_id, "WAITING_DEPOSIT_AMOUNT")
    print(f"DEBUG [handle_deposit_{chain_name}]: Set user {chat_id} state to WAITING_DEPOSIT_AMOUNT")
    
    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, 
                            reply_markup=markup, parse_mode="HTML")
        print(f"DEBUG [handle_deposit_{chain_name}]: Message edited successfully for user {chat_id}")
    except Exception as e:
        print(f"DEBUG [handle_deposit_{chain_name}]: Edit failed, sending new message. Error: {e}")
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
        print(f"DEBUG [handle_deposit_{chain_name}]: New message sent successfully for user {chat_id}")

def handle_deposit_tokens(call):
    """Ask for token contract address first"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    # Get user's selected chain
    from checkbalance import get_user_chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    # Set chain-specific text
    if user_chain == "SOL":
        token_standard = "SPL"
        network_name = "Solana"
        format_text = "Base58 encoded address (32-44 characters)"
        example = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        chain_emoji = "🟣"
    else:  # ETH
        token_standard = "ERC-20"
        network_name = "Ethereum"
        format_text = "0x + 40 characters"
        example = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
        chain_emoji = "🔵"
    
    # Clear all waiting states before starting token deposit flow
    from main import clear_all_waiting_states
    clear_all_waiting_states(user_id)
    
    text = f"""
🪙 <b>DEPOSIT YOUR TOKEN</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {user_chain}

You can deposit ANY {token_standard} token!

📝 <b>Please enter your token contract address:</b>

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
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="deposit")
    menu_btn = InlineKeyboardButton("🏠 Main Menu", callback_data="mainmenu")
    
    markup.add(back_btn, menu_btn)
    
    # Add user to waiting set
    token_contract_waiting.add(chat_id)
    
    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, 
                            reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")


def handle_token_contract_input(message, token_contract_waiting_set):
    """Handle token contract address input and show wallet address"""
    chat_id = message.chat.id
    user_id = message.from_user.id
    contract_address = message.text.strip()
    
    # Validate address format
    if not is_valid_eth_address(contract_address):
        error_text = """
❌ <b>INVALID CONTRACT ADDRESS</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

The address you entered is not valid.

✅ <b>Valid Format:</b>
• Must start with 0x
• Must have exactly 42 characters total
• Only hexadecimal characters (0-9, a-f, A-F)

<b>Example:</b>
0xdAC17F958D2ee523a2206206994597C13D831ec7

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Please try again with a valid address</i>
"""
        markup = InlineKeyboardMarkup(row_width=2)
        retry_btn = InlineKeyboardButton("🔄 Try Again", callback_data="deposit_tokens")
        cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="deposit")
        
        markup.add(retry_btn, cancel_btn)
        
        bot.send_message(chat_id, error_text, reply_markup=markup, parse_mode="HTML")
        token_contract_waiting_set.discard(chat_id)
        return False
    
    # Valid address - show project details and wallet
    token_contract_waiting_set.discard(chat_id)
    
    # Fetch token information
    bot.send_message(chat_id, "🔍 <b>Fetching token information...</b>", parse_mode="HTML")
    token_name, token_symbol = get_token_info(contract_address)
    
    # Get or generate user wallet
    from checkbalance import get_user_wallet, generate_wallet_for_user
    user_wallet = get_user_wallet(user_id)
    
    if not user_wallet:
        # Generate wallet if user doesn't have one
        user_wallet = generate_wallet_for_user(user_id)
    
    wallet_address_wrapped = code_wrap(user_wallet)
    
    # Shorten address for display
    short_address = contract_address[:6] + '...' + contract_address[-4:]
    
    # Get user's chain for display
    from checkbalance import get_user_chain
    user_chain = get_user_chain(user_id) or "ETH"
    network_name = "Solana Mainnet" if user_chain == "SOL" else "Ethereum Mainnet"
    token_standard = "SPL" if user_chain == "SOL" else "ERC-20"
    other_chains = "other chains" if user_chain == "SOL" else "other chains (BSC, Polygon, etc.)"
    
    text = f"""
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

💳 <b>YOUR DEPOSIT WALLET:</b>

{wallet_address_wrapped}

⚠️ <b>IMPORTANT:</b>
• Send your tokens to the wallet address above
• Make sure you're on {network_name}
• Do NOT send from {other_chains}
• Send any amount you want

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Send your tokens to the wallet above</i>
"""
    
    markup = InlineKeyboardMarkup(row_width=2)
    verify_btn = InlineKeyboardButton("✅ Verify Payment", callback_data="verify_payment")
    back_btn = InlineKeyboardButton("🔙 Back", callback_data="deposit")
    menu_btn = InlineKeyboardButton("🏠 Main Menu", callback_data="mainmenu")
    
    markup.add(verify_btn)
    markup.add(back_btn, menu_btn)
    
    bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
    
    # Store contract address and token info for the deposit tracking
    from user_sessions import user_sessions
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {}
    user_sessions[chat_id]['pending_token_deposit'] = contract_address
    user_sessions[chat_id]['pending_token_name'] = token_name
    user_sessions[chat_id]['pending_token_symbol'] = token_symbol
    
    return True 
