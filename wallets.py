# wallets.py

# ETH Wallets for Meta Solana Trade Bot
ETH_WALLETS = [
    "0xEB6AfE393Af1Fe6a2f58f8fb9532Ee92fadC694b",  # Primary wallet
    "0xCF7AEd22e018D81454ac0605aD9532606d034a03",  # Secondary wallet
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
