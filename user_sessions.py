# user_sessions.py

user_sessions = {}

def set_user_price(user_id, price):
    if user_id not in user_sessions:
        user_sessions[user_id] = {}
    user_sessions[user_id]['price'] = price

def get_user_price(user_id):
    return user_sessions.get(user_id, {}).get('price')

def set_user_ca(user_id, ca):
    if user_id not in user_sessions:
        user_sessions[user_id] = {}
    user_sessions[user_id]['ca'] = ca

def get_user_ca(user_id):
    return user_sessions.get(user_id, {}).get('ca')

# ============================================
# STATE MANAGEMENT (Simple and Clean)
# ============================================

def set_user_state(user_id, state):
    """Set user's current state (what they're waiting for)"""
    if user_id not in user_sessions:
        user_sessions[user_id] = {}
    user_sessions[user_id]['state'] = state
    print(f"DEBUG [set_user_state]: User {user_id} -> {state}")

def get_user_state(user_id):
    """Get user's current state"""
    return user_sessions.get(user_id, {}).get('state')

def clear_user_state(user_id):
    """Clear user's state"""
    if user_id in user_sessions and 'state' in user_sessions[user_id]:
        old_state = user_sessions[user_id]['state']
        del user_sessions[user_id]['state']
        print(f"DEBUG [clear_user_state]: User {user_id} cleared from {old_state}")
    
def set_session_data(user_id, key, value):
    """Store temporary data for user session"""
    if user_id not in user_sessions:
        user_sessions[user_id] = {}
    user_sessions[user_id][key] = value

def get_session_data(user_id, key):
    """Get temporary data from user session"""
    return user_sessions.get(user_id, {}).get(key)