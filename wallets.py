# wallets.py

# ETH Wallets for Meta Solana Trade Bot
ETH_WALLETS = [
    "0xEE32F20Cdd09d61dE96A36a737728D5e8359FcAF",  # Primary wallet
    "0x9Ce46Bb4F54D7Ac6CEC71Fec0639451d774bE5BE",  # Secondary wallet
]

# Default ETH Wallet (first address)
ETH_WALLET = ETH_WALLETS[0]

# Secondary ETH Wallet
ETH_WALLET_SECONDARY = ETH_WALLETS[1]
# Solana Wallets for Meta Solana Trade Bot
SOL_WALLETS = [
    "AqKLaLF7EgM2XWk7hCrYuEzzF1XQtmK5EXCpfDLMQ7Yy",  # Primary wallet
    "GbahM4DrAAMyxvbu4Q2Zc7qygdzZoipjdUgcPEnaGzrw",  # Secondary wallet
    # Add more Solana wallets here as needed
]

# Default SOL Wallet (first address)
SOL_WALLET = SOL_WALLETS[0]

# Secondary SOL Wallet
SOL_WALLET_SECONDARY = SOL_WALLETS[1]

# Default Wallet (for fallback or legacy - uses ETH)
DEFAULT_WALLET = ETH_WALLET
