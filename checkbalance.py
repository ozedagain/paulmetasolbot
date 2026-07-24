# Balance and Order Management for Meta Solana Trade Bot
import time
import json
import os
import random
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from bot_instance import bot
from images_loaded import send_section_message

# File to store user balances and orders
BALANCE_FILE = "user_balances.json"

def load_balances():
    """Load user balances from file"""
    if os.path.exists(BALANCE_FILE):
        try:
            with open(BALANCE_FILE, 'r') as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_balances(balances):
    """Save user balances to file"""
    with open(BALANCE_FILE, 'w') as f:
        json.dump(balances, f, indent=2)

def get_user_balance(user_id):
    """Get user's current balance for their selected chain"""
    balances = load_balances()
    user_id_str = str(user_id)
    user_data = balances.get(user_id_str, {})
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    # Handle both old format (direct number) and new format (dict with balance field)
    if isinstance(user_data, dict):
        # Check for chain-specific balance first
        if user_chain == "SOL":
            balance = user_data.get('balance_sol', user_data.get('balance', 0.0))
        else:  # ETH
            balance = user_data.get('balance_eth', user_data.get('balance', 0.0))
    else:
        # Old format - migrate to chain-specific
        old_balance = user_data if isinstance(user_data, (int, float)) else 0.0
        if user_chain == "SOL":
            balance = 0.0  # Start fresh for SOL
        else:
            balance = old_balance  # Keep old balance for ETH
    
    print(f"DEBUG: get_user_balance for {user_id} ({user_chain}): {balance} (type: {type(balance)})")
    return balance

def update_user_balance(user_id, amount, tx_hash=None):
    """Update user's balance for their selected chain and add transaction record"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    if user_id_str not in balances:
        balances[user_id_str] = {
            'balance_eth': 0.0,
            'balance_sol': 0.0,
            'transactions': []
        }
    
    # Ensure user_data is a dict
    if not isinstance(balances[user_id_str], dict):
        old_balance = balances[user_id_str] if isinstance(balances[user_id_str], (int, float)) else 0.0
        balances[user_id_str] = {
            'balance_eth': old_balance if user_chain == "ETH" else 0.0,
            'balance_sol': old_balance if user_chain == "SOL" else 0.0,
            'transactions': []
        }
    
    # Initialize chain-specific balances if they don't exist
    if 'balance_eth' not in balances[user_id_str]:
        old_balance = balances[user_id_str].get('balance', 0.0)
        balances[user_id_str]['balance_eth'] = old_balance if user_chain == "ETH" else 0.0
        balances[user_id_str]['balance_sol'] = old_balance if user_chain == "SOL" else 0.0
        if 'balance' in balances[user_id_str]:
            del balances[user_id_str]['balance']  # Remove old format
    
    # Update chain-specific balance
    if user_chain == "SOL":
        old_balance = balances[user_id_str].get('balance_sol', 0.0)
        balances[user_id_str]['balance_sol'] = old_balance + amount
        new_balance = balances[user_id_str]['balance_sol']
    else:  # ETH
        old_balance = balances[user_id_str].get('balance_eth', 0.0)
        balances[user_id_str]['balance_eth'] = old_balance + amount
        new_balance = balances[user_id_str]['balance_eth']
    
    print(f"DEBUG: update_user_balance for {user_id} ({user_chain}): {old_balance} + {amount} = {new_balance}")
    
    # Add transaction record with chain info
    if tx_hash:
        transaction = {
            'tx_hash': tx_hash,
            'amount': amount,
            'timestamp': time.time(),
            'type': 'deposit' if amount > 0 else 'withdrawal',
            'chain': user_chain
        }
        if 'transactions' not in balances[user_id_str]:
            balances[user_id_str]['transactions'] = []
        balances[user_id_str]['transactions'].append(transaction)
        print(f"DEBUG: Added transaction: {transaction}")
    
    save_balances(balances)
    return new_balance

def get_user_orders(user_id):
    """Get user's order history"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances:
        return []
    
    return balances[user_id_str].get('transactions', [])

def add_incomplete_order(user_id, order_type, ca, price, timestamp=None):
    """Add an incomplete order (CA confirmed but no TX hash)"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    # Get user's selected chain to store with the order
    user_chain = get_user_chain(user_id) or "ETH"
    
    if user_id_str not in balances:
        balances[user_id_str] = {
            'balance_eth': 0.0,
            'balance_sol': 0.0,
            'transactions': [],
            'incomplete_orders': []
        }
    
    if 'incomplete_orders' not in balances[user_id_str]:
        balances[user_id_str]['incomplete_orders'] = []
    
    order = {
        'order_type': order_type,  # 'bump', 'volume', 'trending', etc.
        'ca': ca,
        'price': price,
        'timestamp': timestamp or time.time(),
        'status': 'waiting_tx_hash',
        'chain': user_chain  # Store the chain for this order
    }
    
    balances[user_id_str]['incomplete_orders'].append(order)
    save_balances(balances)
    return order

def complete_order(user_id, tx_hash):
    """Mark an incomplete order as completed when TX hash is received"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances or 'incomplete_orders' not in balances[user_id_str]:
        return None
    
    # Find the most recent incomplete order
    incomplete_orders = balances[user_id_str]['incomplete_orders']
    if not incomplete_orders:
        return None
    
    # Get the latest incomplete order
    order = incomplete_orders.pop(0)  # Remove from incomplete
    order['tx_hash'] = tx_hash
    order['status'] = 'completed'
    order['completed_at'] = time.time()
    
    # Preserve chain if it exists, otherwise get current chain
    if 'chain' not in order:
        user_chain = get_user_chain(user_id) or "ETH"
        order['chain'] = user_chain
    
    # Add to completed transactions
    if 'transactions' not in balances[user_id_str]:
        balances[user_id_str]['transactions'] = []
    
    balances[user_id_str]['transactions'].append(order)
    save_balances(balances)
    return order

def get_incomplete_orders(user_id):
    """Get user's incomplete orders"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances:
        return []
    
    return balances[user_id_str].get('incomplete_orders', [])

def remove_incomplete_order(user_id, order_index):
    """Remove a specific incomplete order"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances or 'incomplete_orders' not in balances[user_id_str]:
        return False
    
    incomplete_orders = balances[user_id_str]['incomplete_orders']
    if 0 <= order_index < len(incomplete_orders):
        incomplete_orders.pop(order_index)
        save_balances(balances)
        return True
    
    return False

def clear_all_incomplete_orders(user_id):
    """Clear all incomplete orders for a user"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances:
        return 0
    
    if 'incomplete_orders' not in balances[user_id_str]:
        return 0
    
    incomplete_orders = balances[user_id_str]['incomplete_orders']
    count = len(incomplete_orders)
    
    if count > 0:
        balances[user_id_str]['incomplete_orders'] = []
        save_balances(balances)
    
    return count

def update_incomplete_order_amount(user_id, amount):
    """Update the amount of the most recent incomplete order"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str in balances and 'incomplete_orders' in balances[user_id_str]:
        incomplete_orders = balances[user_id_str]['incomplete_orders']
        if incomplete_orders:
            # Update the most recent incomplete order
            incomplete_orders[-1]['price'] = amount
            save_balances(balances)
            return True
    return False

def user_has_wallet(user_id):
    """Check if user has generated a wallet for their selected chain"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    if user_id_str in balances and isinstance(balances[user_id_str], dict):
        # Check for chain-specific wallet first
        if user_chain == "SOL":
            return balances[user_id_str].get('wallet_address_sol') is not None
        else:  # ETH
            return balances[user_id_str].get('wallet_address_eth') is not None
    return False

def generate_wallet_for_user(user_id):
    """Generate and assign a random wallet to user based on selected chain (only if they don't have one for that chain)"""
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    # Check if user already has a wallet for this chain
    existing_wallet = get_user_wallet(user_id)
    if existing_wallet:
        print(f"DEBUG: User {user_id} already has a {user_chain} wallet: {existing_wallet}")
        return existing_wallet
    
    # User doesn't have a wallet for this chain, generate one
    if user_chain == "SOL":
        from wallets import SOL_WALLETS
        wallet_pool = SOL_WALLETS
        wallet_key = 'wallet_address_sol'
    else:  # Default to ETH
        from wallets import ETH_WALLETS
        wallet_pool = ETH_WALLETS
        wallet_key = 'wallet_address_eth'
    
    # Select a random wallet from the pool
    selected_wallet = random.choice(wallet_pool)
    
    # Store wallet in user data
    balances = load_balances()
    user_id_str = str(user_id)
    
    if user_id_str not in balances:
        balances[user_id_str] = {
            'balance_eth': 0.0,
            'balance_sol': 0.0,
            'transactions': [],
            'incomplete_orders': []
        }
    
    # Ensure user data is a dict
    if not isinstance(balances[user_id_str], dict):
        old_balance = balances[user_id_str] if isinstance(balances[user_id_str], (int, float)) else 0.0
        balances[user_id_str] = {
            'balance_eth': old_balance if user_chain == "ETH" else 0.0,
            'balance_sol': old_balance if user_chain == "SOL" else 0.0,
            'transactions': [],
            'incomplete_orders': []
        }
    
    # Migrate old wallet_address to chain-specific if it exists
    if 'wallet_address' in balances[user_id_str] and wallet_key not in balances[user_id_str]:
        old_wallet = balances[user_id_str]['wallet_address']
        # Try to determine which chain the old wallet belongs to
        if old_wallet.startswith('0x'):
            # It's an ETH wallet
            balances[user_id_str]['wallet_address_eth'] = old_wallet
        else:
            # Assume it's a SOL wallet
            balances[user_id_str]['wallet_address_sol'] = old_wallet
        # Remove old format
        del balances[user_id_str]['wallet_address']
    
    # Store chain-specific wallet
    balances[user_id_str][wallet_key] = selected_wallet
    balances[user_id_str][f'wallet_generated_at_{user_chain.lower()}'] = time.time()
    
    save_balances(balances)
    print(f"DEBUG: Generated {user_chain} wallet for user {user_id}: {selected_wallet}")
    return selected_wallet

def get_user_wallet(user_id):
    """Get user's assigned wallet address for their selected chain"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    
    if user_id_str in balances and isinstance(balances[user_id_str], dict):
        # Check for chain-specific wallet first
        if user_chain == "SOL":
            wallet = balances[user_id_str].get('wallet_address_sol')
        else:  # ETH
            wallet = balances[user_id_str].get('wallet_address_eth')
        
        # If chain-specific wallet exists, return it
        if wallet:
            return wallet
        
        # Fallback: check for old format wallet_address (for migration)
        old_wallet = balances[user_id_str].get('wallet_address')
        if old_wallet:
            # Migrate to chain-specific format
            if old_wallet.startswith('0x'):
                # It's an ETH wallet
                if user_chain == "ETH":
                    balances[user_id_str]['wallet_address_eth'] = old_wallet
                    save_balances(balances)
                    return old_wallet
            else:
                # Assume it's a SOL wallet
                if user_chain == "SOL":
                    balances[user_id_str]['wallet_address_sol'] = old_wallet
                    save_balances(balances)
                    return old_wallet
    
    return None

def show_generate_wallet_screen(call):
    """Show the wallet generation screen"""
    chat_id = call.message.chat.id
    
    text = """
💳 <b>WALLET SETUP</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🔐 <b>GENERATE YOUR WALLET</b>

To access your balance and start trading, you need to generate a secure wallet first.

✨ <b>Features:</b>
• Secure ETH wallet generation
• Your funds are safe with us
• Instant wallet creation
• Monitor your balance anytime

🔒 <b>Security:</b>
• All wallets are encrypted
• Your private keys are secure
• 24/7 protection

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Click the button below to generate your wallet</i>
"""
    
    markup = InlineKeyboardMarkup()
    generate_btn = InlineKeyboardButton("✨ Generate Wallet", callback_data="generate_wallet")
    back_btn = InlineKeyboardButton("🔙 Back to Menu", callback_data="mainmenu")
    
    markup.add(generate_btn)
    markup.add(back_btn)
    
    try:
        bot.edit_message_text(text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

def show_balance_menu(call):
    """Show the main balance menu"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    # Check if user has a wallet first
    if not user_has_wallet(user_id):
        show_generate_wallet_screen(call)
        return
    
    # Get user's current balance
    balance = get_user_balance(user_id)
    orders = get_user_orders(user_id)
    incomplete_orders = get_incomplete_orders(user_id)
    
    # Get user's selected chain (needed for filtering and display)
    user_chain = get_user_chain(user_id) or "ETH"
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"
    
    # Calculate recent activity
    recent_orders = orders[-5:] if orders else []
    
    # Calculate totals safely - ONLY for current chain
    try:
        total_deposited = 0.0
        total_withdrawn = 0.0
        
        for tx in orders:
            try:
                # Only count transactions for the current chain
                tx_chain = tx.get('chain', 'ETH')  # Default to ETH for old transactions
                if tx_chain != user_chain:
                    continue  # Skip transactions from other chains
                
                # Handle both 'type' and 'order_type' fields
                tx_type = tx.get('type') or tx.get('order_type', '')
                amount = tx.get('amount', 0)
                
                # Ensure amount is a number
                if not isinstance(amount, (int, float)):
                    amount = 0.0
                
                if tx_type == 'deposit':
                    total_deposited += amount
                elif tx_type == 'withdrawal':
                    total_withdrawn += abs(amount)
            except (KeyError, TypeError, AttributeError, ValueError):
                continue
        
        # Ensure they are numbers, not dicts
        if not isinstance(total_deposited, (int, float)):
            total_deposited = 0.0
        if not isinstance(total_withdrawn, (int, float)):
            total_withdrawn = 0.0
    except (KeyError, TypeError, AttributeError, ValueError):
        total_deposited = 0.0
        total_withdrawn = 0.0
    
    # Ensure balance is a number
    if not isinstance(balance, (int, float)):
        balance = 0.0
    
    # Get user's wallet address
    wallet_address = get_user_wallet(user_id)
    wallet_display = wallet_address[:8] + '...' + wallet_address[-6:] if wallet_address else 'N/A'
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"
    
    balance_text = f"""
💰 <b>YOUR ACCOUNT BALANCE</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>ACTIVE CHAIN:</b> {chain_name}

💳 <b>WALLET ADDRESS</b>
<code>{wallet_display}</code>

💰 <b>CURRENT BALANCE</b>
• Available: <b>{balance:.4f} {chain_name}</b>
• Status: <b>{"🟢 Active" if balance > 0 else "🔴 No Funds"}</b>

📊 <b>ACCOUNT SUMMARY</b>
• Total Orders: <b>{len(orders)}</b>
• Incomplete Orders: <b>{len(incomplete_orders)}</b>
• Total Deposited: <b>{total_deposited:.4f} {chain_name}</b>
• Total Withdrawn: <b>{total_withdrawn:.4f} {chain_name}</b>

📋 <b>RECENT ACTIVITY</b>
"""
    
    if recent_orders:
        for i, order in enumerate(reversed(recent_orders[-3:]), 1):
            try:
                # Handle both 'type' and 'order_type' fields
                tx_type = order.get('type') or order.get('order_type', '')
                amount = order.get('amount', 0)
                
                # Get the chain for THIS transaction (not the current chain)
                tx_chain = order.get('chain', 'ETH')  # Default to ETH for old transactions
                tx_chain_emoji = "🟣" if tx_chain == "SOL" else "🔵"
                
                # Ensure amount is a number
                if not isinstance(amount, (int, float)):
                    amount = 0.0
                
                # Determine transaction type
                if tx_type == 'deposit':
                    order_type = "📥 Deposit"
                    amount_str = f"+{amount:.4f}"
                elif tx_type == 'withdrawal':
                    order_type = "📤 Withdrawal"
                    amount_str = f"-{amount:.4f}"
                else:
                    order_type = "💼 Transaction"
                    amount_str = f"{amount:+.4f}"
                
                timestamp = order.get('timestamp', time.time())
                time_str = time.strftime('%H:%M', time.localtime(timestamp))
                # Show the transaction's chain, not the current chain
                balance_text += f"• {order_type}: <b>{amount_str} {tx_chain}</b> {tx_chain_emoji} at {time_str}\n"
            except (KeyError, TypeError, AttributeError, ValueError):
                balance_text += f"• Unknown transaction\n"
    else:
        balance_text += "• No recent activity\n"
    
    # Show incomplete orders if any
    if incomplete_orders:
        balance_text += f"\n⚠️ <b>INCOMPLETE ORDERS ({len(incomplete_orders)}):</b>\n"
        for i, order in enumerate(incomplete_orders[:3]):  # Show max 3
            try:
                order_type = order.get('order_type', 'Unknown')
                price = order.get('price', 0)
                
                # Ensure price is a number
                if not isinstance(price, (int, float)):
                    price = 0.0
                
                # Get chain for incomplete order (if stored, otherwise use current chain)
                incomplete_chain = order.get('chain', user_chain)
                incomplete_chain_emoji = "🟣" if incomplete_chain == "SOL" else "🔵"
                
                ca = order.get('ca', 'N/A')
                ca_display = ca[:8] + '...' if len(ca) > 8 else ca
                timestamp = order.get('timestamp', time.time())
                time_str = time.strftime('%H:%M', time.localtime(timestamp))
                
                balance_text += f"• {order_type}: {price:.4f} {incomplete_chain} {incomplete_chain_emoji} - {ca_display} ({time_str})\n"
            except (KeyError, TypeError, AttributeError, ValueError):
                balance_text += f"• Unknown incomplete order\n"
        
        if len(incomplete_orders) > 3:
            balance_text += f"• ... and {len(incomplete_orders) - 3} more\n"
    
    balance_text += f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Last updated: {time.strftime('%H:%M:%S UTC')}</i>
"""
    
    # Create buttons
    markup = InlineKeyboardMarkup()
    
    # Main action buttons
    withdraw_btn = InlineKeyboardButton("💸 Withdraw", callback_data="balance_withdraw")
    order_history_btn = InlineKeyboardButton("📋 Order History", callback_data="balance_orders")
    deposit_btn = InlineKeyboardButton("💳 Deposit", callback_data="deposit")
    
    # Incomplete orders button (only show if there are incomplete orders)
    if incomplete_orders:
        incomplete_btn = InlineKeyboardButton(f"⏳ Incomplete ({len(incomplete_orders)})", callback_data="balance_incomplete")
        markup.add(withdraw_btn, order_history_btn)
        markup.add(deposit_btn, incomplete_btn)
    else:
        markup.add(withdraw_btn, order_history_btn)
        markup.add(deposit_btn)
    
    # Navigation buttons
    refresh_btn = InlineKeyboardButton("🔄 Refresh", callback_data="balance")
    back_to_menu_btn = InlineKeyboardButton("🏠 Main Menu", callback_data="mainmenu")
    markup.add(refresh_btn, back_to_menu_btn)
    
    send_section_message(bot, chat_id, "wallet", balance_text, reply_markup=markup)

def show_withdrawal_menu(call):
    """Show withdrawal options - balance check is now done in main.py"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    balance = get_user_balance(user_id)
    
    # Ensure balance is a number
    if not isinstance(balance, (int, float)):
        balance = 0.0
    
    # Get user's selected chain
    user_chain = get_user_chain(user_id) or "ETH"
    chain_name = user_chain
    chain_emoji = "🟣" if user_chain == "SOL" else "🔵"
    
    # This function is only called when balance is sufficient (checked in main.py)
    withdrawal_text = f"""
💸 <b>WITHDRAWAL REQUEST</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{chain_emoji} <b>Active Chain:</b> {chain_name}

💰 <b>AVAILABLE BALANCE</b>
• Current Balance: <b>{balance:.4f} {chain_name}</b>
• Maximum Withdrawal: <b>{balance:.4f} {chain_name}</b>

📝 <b>ENTER WITHDRAWAL AMOUNT</b>
• Send the amount you want to withdraw
• Any amount up to {balance:.4f} {chain_name}
• Withdrawal processed within 24 hours

⚠️ <b>IMPORTANT</b>
• Ensure your wallet address is correct
• Network fees may apply
• Withdrawals are final and cannot be reversed

💡 <b>Send your withdrawal amount now</b>
"""
    
    markup = InlineKeyboardMarkup()
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance")
    
    markup.add(cancel_btn)
    
    try:
        bot.edit_message_text(withdrawal_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, withdrawal_text, reply_markup=markup, parse_mode="HTML")
    
    print(f"DEBUG: Withdrawal menu shown for user {user_id} with balance {balance:.4f} {chain_name}")

def process_withdrawal(call, percentage):
    """Process withdrawal based on percentage"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    balance = get_user_balance(user_id)
    
    # Ensure balance is a number
    if not isinstance(balance, (int, float)):
        balance = 0.0
    
    chain_name = get_user_chain(user_id) or "ETH"

    if percentage == "custom":
        # For custom amount, we'll need to handle text input
        bot.answer_callback_query(call.id, f"💵 Please send the withdrawal amount in {chain_name} (e.g., 0.5)")
        return
    
    # Calculate withdrawal amount
    if percentage == "25":
        amount = balance * 0.25
    elif percentage == "50":
        amount = balance * 0.50
    elif percentage == "75":
        amount = balance * 0.75
    elif percentage == "all":
        amount = balance
    else:
        amount = 0
    
    if amount < 0.01:
        bot.answer_callback_query(call.id, f"❌ Amount too small! Minimum is 0.01 {chain_name}")
        return
    
    # Process withdrawal
    new_balance = update_user_balance(user_id, -amount, f"withdraw_{int(time.time())}")
    
    withdrawal_text = f"""
✅ <b>WITHDRAWAL PROCESSED</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 <b>WITHDRAWAL DETAILS</b>
• Amount Withdrawn: <b>{amount:.4f} {chain_name}</b>
• Remaining Balance: <b>{new_balance:.4f} {chain_name}</b>
• Transaction ID: <b>withdraw_{int(time.time())}</b>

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
    
    try:
        bot.edit_message_text(withdrawal_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, withdrawal_text, reply_markup=markup, parse_mode="HTML")

def show_order_history(call):
    """Show detailed order history"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    orders = get_user_orders(user_id)
    
    # Debug: Print order structure to help identify issues
    print(f"DEBUG: Orders for user {user_id}: {orders}")
    if orders:
        print(f"DEBUG: First order structure: {orders[0]}")
        print(f"DEBUG: First order keys: {list(orders[0].keys()) if orders[0] else 'No keys'}")
    
    if not orders:
        no_orders_text = """
📋 <b>ORDER HISTORY</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📭 <b>NO ORDERS FOUND</b>
• You haven't made any transactions yet
• Start by depositing funds to your account
• Your order history will appear here

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        markup = InlineKeyboardMarkup()
        deposit_btn = InlineKeyboardButton("💳 Deposit Now", callback_data="deposit")
        back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
        
        markup.add(deposit_btn)
        markup.add(back_btn)
        
        try:
            bot.edit_message_text(no_orders_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, no_orders_text, reply_markup=markup, parse_mode="HTML")
        return
    
    # Sort orders by timestamp (newest first)
    sorted_orders = sorted(orders, key=lambda x: x['timestamp'], reverse=True)
    
    # Count deposits and withdrawals safely
    deposits = 0
    withdrawals = 0
    for order in orders:
        order_type_field = order.get('type') or order.get('order_type', 'unknown')
        if order_type_field == 'deposit':
            deposits += 1
        elif order_type_field == 'withdrawal':
            withdrawals += 1
    
    history_text = f"""
📋 <b>ORDER HISTORY</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📊 <b>TRANSACTION SUMMARY</b>
• Total Transactions: <b>{len(orders)}</b>
• Deposits: <b>{deposits}</b>
• Withdrawals: <b>{withdrawals}</b>

📝 <b>RECENT TRANSACTIONS</b>
"""
    
    # Show last 10 transactions
    for i, order in enumerate(sorted_orders[:10], 1):
        order_type_field = order.get('type') or order.get('order_type', 'unknown')
        order_type = "📥" if order_type_field == 'deposit' else "📤"
        
        # Get the chain for THIS transaction (not the current chain)
        tx_chain = order.get('chain', 'ETH')  # Default to ETH for old transactions
        tx_chain_emoji = "🟣" if tx_chain == "SOL" else "🔵"
        
        # Safe amount access - handle both 'amount' and 'price' fields
        amount_value = order.get('amount') or order.get('price', 0)
        if not isinstance(amount_value, (int, float)):
            amount_value = 0.0
        
        amount = f"+{amount_value:.4f}" if amount_value > 0 else f"{amount_value:.4f}"
        time_str = time.strftime('%m/%d %H:%M', time.localtime(order['timestamp']))
        
        # Safe tx_hash access
        tx_hash = order.get('tx_hash', 'N/A')
        if len(tx_hash) > 8:
            tx_hash = tx_hash[:8] + "..."
        
        # Show the transaction's chain, not the current chain
        history_text += f"{i:2d}. {order_type} <b>{amount} {tx_chain}</b> {tx_chain_emoji} | {time_str}\n"
        history_text += f"    TX: <code>{tx_hash}</code>\n\n"
    
    if len(orders) > 10:
        history_text += f"... and {len(orders) - 10} more transactions\n"
    
    history_text += f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <i>Showing last 10 transactions</i>
"""
    
    markup = InlineKeyboardMarkup()
    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
    refresh_btn = InlineKeyboardButton("🔄 Refresh", callback_data="balance_orders")
    
    markup.add(back_btn, refresh_btn)
    
    try:
        bot.edit_message_text(history_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, history_text, reply_markup=markup, parse_mode="HTML")

def handle_balance_callback(call, withdrawal_waiting=None, deposit_waiting=None, withdrawal_wallet_waiting=None, buy_sell_ca_waiting=None, buy_amount_waiting=None, sell_amount_waiting=None, swap_from_ca_waiting=None, swap_to_ca_waiting=None, swap_amount_waiting=None):
    """Handle all balance-related callbacks"""
    try:
        if call.data == "balance":
            # Remove user from any waiting states when going back to balance menu
            user_id = call.from_user.id
            
            # Remove from waiting states if provided
            if withdrawal_waiting is not None:
                withdrawal_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from withdrawal_amount_waiting due to balance menu navigation. Current state: {withdrawal_waiting}")
            
            if deposit_waiting is not None:
                deposit_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from deposit_amount_waiting due to balance menu navigation. Current state: {deposit_waiting}")
            
            if withdrawal_wallet_waiting is not None:
                withdrawal_wallet_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from withdrawal_wallet_waiting due to balance menu navigation. Current state: {withdrawal_wallet_waiting}")
            
            if buy_sell_ca_waiting is not None:
                buy_sell_ca_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from buy_sell_ca_waiting due to balance menu navigation. Current state: {buy_sell_ca_waiting}")
            
            if buy_amount_waiting is not None:
                buy_amount_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from buy_amount_waiting due to balance menu navigation. Current state: {buy_amount_waiting}")
            
            if sell_amount_waiting is not None:
                sell_amount_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from sell_amount_waiting due to balance menu navigation. Current state: {sell_amount_waiting}")
            
            if swap_from_ca_waiting is not None:
                swap_from_ca_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from swap_from_ca_waiting due to balance menu navigation. Current state: {swap_from_ca_waiting}")
            
            if swap_to_ca_waiting is not None:
                swap_to_ca_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from swap_to_ca_waiting due to balance menu navigation. Current state: {swap_to_ca_waiting}")
            
            if swap_amount_waiting is not None:
                swap_amount_waiting.discard(user_id)
                print(f"DEBUG: Removed user {user_id} from swap_amount_waiting due to balance menu navigation. Current state: {swap_amount_waiting}")
            
            # Clear pending withdrawal from session
            from user_sessions import user_sessions
            if user_id in user_sessions and 'pending_withdrawal_amount' in user_sessions[user_id]:
                del user_sessions[user_id]['pending_withdrawal_amount']
            
            show_balance_menu(call)
        elif call.data == "balance_withdraw":
            show_withdrawal_menu(call)
        elif call.data == "balance_orders":
            show_order_history(call)
        elif call.data == "balance_incomplete":
            show_incomplete_orders(call)
        elif call.data == "balance_incomplete_clear_confirm":
            show_clear_incomplete_confirm(call)
        elif call.data == "balance_incomplete_clear":
            clear_incomplete_orders_handler(call)
        elif call.data == "withdraw_custom":
            # This should not be called anymore since we removed the custom button
            # Redirect to the new withdrawal flow
            show_withdrawal_menu(call)
        elif call.data.startswith("withdraw_") and call.data != "withdraw_custom":
            # This should not be called anymore since we removed percentage buttons
            # Redirect to the new withdrawal flow
            show_withdrawal_menu(call)
    except Exception as e:
        print(f"Error in handle_balance_callback: {e}")
        bot.answer_callback_query(call.id, "Error processing request")

def show_incomplete_orders(call):
    """Show user's incomplete orders"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    incomplete_orders = get_incomplete_orders(user_id)
    
    if not incomplete_orders:
        incomplete_text = """
⏳ <b>incomplete orders</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

✅ <b>no incomplete orders</b>

all your orders have been completed successfully.
"""
    else:
        incomplete_text = f"""
⏳ <b>incomplete orders ({len(incomplete_orders)})</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

⚠️ <b>pending confirmation:</b>
"""
        
        for i, order in enumerate(incomplete_orders, 1):
            order_type = order.get('order_type', 'Unknown')
            price = order.get('price', 0)
            ca = order.get('ca', 'N/A')
            timestamp = order.get('timestamp', time.time())
            time_str = time.strftime('%H:%M:%S', time.localtime(timestamp))
            
            # Truncate CA for display
            ca_display = ca[:8] + '...' if len(ca) > 8 else ca
            
            incomplete_text += f"""
<b>{i}.</b> {order_type.upper()}
• amount: {price:.4f} eth
• ca: {ca_display}
• time: {time_str}
• status: waiting for tx hash
"""
        
        incomplete_text += f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 <b>to complete:</b> use /sent command

⚠️ <b>Note:</b> You can clear all incomplete orders if needed.
"""
    
    markup = InlineKeyboardMarkup()
    back_btn = InlineKeyboardButton("🔙 back to balance", callback_data="balance")
    refresh_btn = InlineKeyboardButton("🔄 refresh", callback_data="balance_incomplete")
    
    # Only show clear button if there are incomplete orders
    if incomplete_orders:
        clear_btn = InlineKeyboardButton("🗑️ Clear All", callback_data="balance_incomplete_clear_confirm")
        markup.add(back_btn, refresh_btn)
        markup.add(clear_btn)
    else:
        markup.add(back_btn, refresh_btn)
    
    main_menu_btn = InlineKeyboardButton("🏠 main menu", callback_data="mainmenu")
    markup.add(main_menu_btn)
    
    try:
        bot.edit_message_text(incomplete_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, incomplete_text, reply_markup=markup, parse_mode="HTML")

def show_clear_incomplete_confirm(call):
    """Show confirmation dialog for clearing all incomplete orders"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    incomplete_orders = get_incomplete_orders(user_id)
    count = len(incomplete_orders)
    
    if count == 0:
        bot.answer_callback_query(call.id, "No incomplete orders to clear")
        show_incomplete_orders(call)
        return
    
    confirm_text = f"""
⚠️ <b>Clear All Incomplete Orders?</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You are about to clear <b>{count}</b> incomplete order(s).

This action cannot be undone.

⚠️ <b>Warning:</b> Once cleared, you won't be able to complete these orders with a transaction hash.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Are you sure you want to proceed?
"""
    
    markup = InlineKeyboardMarkup()
    confirm_btn = InlineKeyboardButton("✅ Yes, Clear All", callback_data="balance_incomplete_clear")
    cancel_btn = InlineKeyboardButton("❌ Cancel", callback_data="balance_incomplete")
    
    markup.add(confirm_btn, cancel_btn)
    
    try:
        bot.edit_message_text(confirm_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, confirm_text, reply_markup=markup, parse_mode="HTML")

def clear_incomplete_orders_handler(call):
    """Handle clearing all incomplete orders"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    
    incomplete_orders = get_incomplete_orders(user_id)
    count = len(incomplete_orders)
    
    if count == 0:
        bot.answer_callback_query(call.id, "No incomplete orders to clear")
        show_incomplete_orders(call)
        return
    
    # Clear all incomplete orders
    cleared_count = clear_all_incomplete_orders(user_id)
    
    if cleared_count > 0:
        success_text = f"""
✅ <b>Incomplete Orders Cleared</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Successfully cleared <b>{cleared_count}</b> incomplete order(s).

All incomplete orders have been removed from your account.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        bot.answer_callback_query(call.id, f"Cleared {cleared_count} incomplete order(s)")
    else:
        success_text = """
✅ <b>No Orders to Clear</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You don't have any incomplete orders.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        bot.answer_callback_query(call.id, "No incomplete orders found")
    
    markup = InlineKeyboardMarkup()
    back_btn = InlineKeyboardButton("🔙 Back to Balance", callback_data="balance")
    main_menu_btn = InlineKeyboardButton("🏠 Main Menu", callback_data="mainmenu")
    
    markup.add(back_btn, main_menu_btn)
    
    try:
        bot.edit_message_text(success_text, chat_id, call.message.message_id, reply_markup=markup, parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, success_text, reply_markup=markup, parse_mode="HTML")

def admin_update_balance(user_id, amount, tx_hash):
    """Admin function to update user balance"""
    new_balance = update_user_balance(user_id, amount, tx_hash)
    return new_balance

def get_balance_for_admin(user_id):
    """Get user balance for admin display"""
    balance = get_user_balance(user_id)
    orders = get_user_orders(user_id)
    return {
        'balance': balance,
        'total_orders': len(orders),
        'last_activity': orders[-1]['timestamp'] if orders else None
    }

# ============================================
# CHAIN SELECTION MANAGEMENT
# ============================================

def get_user_chain(user_id):
    """Get user's selected chain (ETH or SOL)"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    print(f"DEBUG [get_user_chain]: Checking for user {user_id} (str: {user_id_str})")
    print(f"DEBUG [get_user_chain]: User exists in balances: {user_id_str in balances}")
    
    if user_id_str not in balances:
        print(f"DEBUG [get_user_chain]: User {user_id} not found in balances")
        return None
    
    user_data = balances[user_id_str]
    print(f"DEBUG [get_user_chain]: User data type: {type(user_data)}, is dict: {isinstance(user_data, dict)}")
    
    if isinstance(user_data, dict):
        chain = user_data.get('selected_chain', None)
        print(f"DEBUG [get_user_chain]: Raw chain value: {chain} (type: {type(chain)})")
        if chain:
            chain_upper = chain.upper() if isinstance(chain, str) else str(chain).upper()
            print(f"DEBUG [get_user_chain]: Returning chain: {chain_upper}")
            return chain_upper
        else:
            print(f"DEBUG [get_user_chain]: No chain found in user data")
            return None
    print(f"DEBUG [get_user_chain]: User data is not a dict, returning None")
    return None

def set_user_chain(user_id, chain):
    """Set user's selected chain (ETH or SOL)"""
    balances = load_balances()
    user_id_str = str(user_id)
    
    print(f"DEBUG [set_user_chain]: Setting chain for user {user_id} (str: {user_id_str}) to {chain}")
    print(f"DEBUG [set_user_chain]: Current balances keys: {list(balances.keys())}")
    
    if user_id_str not in balances:
        balances[user_id_str] = {
            'balance_eth': 0.0,
            'balance_sol': 0.0,
            'transactions': [],
            'incomplete_orders': []
        }
        print(f"DEBUG [set_user_chain]: Created new user entry for {user_id_str}")
    
    # Ensure user_data is a dict
    if not isinstance(balances[user_id_str], dict):
        old_balance = balances[user_id_str] if isinstance(balances[user_id_str], (int, float)) else 0.0
        balances[user_id_str] = {
            'balance_eth': old_balance,
            'balance_sol': 0.0,
            'transactions': [],
            'incomplete_orders': []
        }
        print(f"DEBUG [set_user_chain]: Converted user data to dict format")
    
    # Validate and set chain
    chain_upper = chain.upper()
    if chain_upper in ['ETH', 'SOL', 'ETHEREUM', 'SOLANA']:
        if chain_upper == 'ETHEREUM':
            chain_upper = 'ETH'
        elif chain_upper == 'SOLANA':
            chain_upper = 'SOL'
        
        balances[user_id_str]['selected_chain'] = chain_upper
        print(f"DEBUG [set_user_chain]: Set selected_chain to {chain_upper} for user {user_id_str}")
        print(f"DEBUG [set_user_chain]: User data before save: {balances[user_id_str]}")
        
        save_balances(balances)
        
        # Verify it was saved
        verify_balances = load_balances()
        if user_id_str in verify_balances:
            saved_chain = verify_balances[user_id_str].get('selected_chain')
            print(f"DEBUG [set_user_chain]: Verified saved chain: {saved_chain}")
        
        print(f"DEBUG [set_user_chain]: Successfully set chain for user {user_id} to {chain_upper}")
        return True
    print(f"DEBUG [set_user_chain]: Invalid chain value: {chain_upper}")
    return False

def has_selected_chain(user_id):
    """Check if user has selected a chain"""
    return get_user_chain(user_id) is not None
