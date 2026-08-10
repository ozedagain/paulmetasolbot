"""Chain-aware token metadata lookup with keyless and optional fallbacks."""

from dataclasses import dataclass
import os
from typing import Optional

import requests


DEFAULT_TIMEOUT = 6
SOL_TOKEN_PROGRAMS = {
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
}


@dataclass(frozen=True)
class TokenInfo:
    address: str
    chain: str
    name: str
    symbol: str
    source: str
    verified_on_chain: bool = False
    price_usd: Optional[object] = None
    market_cap: Optional[object] = None
    volume_24h: Optional[object] = None
    liquidity_usd: Optional[object] = None
    project_url: Optional[str] = None

    @property
    def found(self):
        return self.name != "Unknown Token" or self.symbol != "UNKNOWN"


def _clean_text(value, fallback):
    if not isinstance(value, str):
        return fallback
    value = value.replace("\x00", "").strip()
    return value[:100] if value else fallback


def _request_json(url, **kwargs):
    response = requests.get(url, timeout=DEFAULT_TIMEOUT, **kwargs)
    response.raise_for_status()
    return response.json()


def _addresses_match(left, right, chain):
    if not left or not right:
        return False
    return left == right if chain == "SOL" else left.lower() == right.lower()


def _from_dexscreener(address, chain):
    data = _request_json(
        f"https://api.dexscreener.com/latest/dex/tokens/{address}"
    )
    chain_id = "solana" if chain == "SOL" else "ethereum"
    pairs = data.get("pairs") or []
    ordered_pairs = [pair for pair in pairs if pair.get("chainId") == chain_id]
    ordered_pairs.extend(pair for pair in pairs if pair not in ordered_pairs)

    for pair in ordered_pairs:
        for side in ("baseToken", "quoteToken"):
            token = pair.get(side) or {}
            if _addresses_match(token.get("address"), address, chain):
                return TokenInfo(
                    address,
                    chain,
                    _clean_text(token.get("name"), "Unknown Token"),
                    _clean_text(token.get("symbol"), "UNKNOWN"),
                    "DexScreener",
                    price_usd=pair.get("priceUsd"),
                    market_cap=pair.get("marketCap") or pair.get("fdv"),
                    volume_24h=(pair.get("volume") or {}).get("h24"),
                    liquidity_usd=(pair.get("liquidity") or {}).get("usd"),
                    project_url=(
                        f"https://dexscreener.com/{pair.get('chainId')}/"
                        f"{pair.get('pairAddress')}"
                        if pair.get("chainId") and pair.get("pairAddress")
                        else None
                    ),
                )
    return None


def _from_pump_fun(address):
    endpoints = (
        f"https://frontend-api-v3.pump.fun/coins/{address}",
        f"https://frontend-api.pump.fun/coins/{address}",
    )
    for endpoint in endpoints:
        try:
            data = _request_json(endpoint)
            if data and (not data.get("mint") or data.get("mint") == address):
                name = _clean_text(data.get("name"), "Unknown Token")
                symbol = _clean_text(data.get("symbol"), "UNKNOWN")
                if name != "Unknown Token" or symbol != "UNKNOWN":
                    return TokenInfo(address, "SOL", name, symbol, "Pump.fun")
        except (requests.RequestException, ValueError, TypeError):
            continue
    return None


def _from_helius(address):
    api_key = os.getenv("HELIUS_API_KEY", "").strip()
    if not api_key:
        return None

    response = requests.post(
        f"https://mainnet.helius-rpc.com/?api-key={api_key}",
        json={
            "jsonrpc": "2.0",
            "id": "token-lookup",
            "method": "getAsset",
            "params": {"id": address},
        },
        timeout=DEFAULT_TIMEOUT,
    )
    response.raise_for_status()
    result = response.json().get("result") or {}
    metadata = (result.get("content") or {}).get("metadata") or {}
    token_info = result.get("token_info") or {}
    name = _clean_text(metadata.get("name"), "Unknown Token")
    symbol = _clean_text(
        metadata.get("symbol") or token_info.get("symbol"), "UNKNOWN"
    )
    if name == "Unknown Token" and symbol == "UNKNOWN":
        return None
    return TokenInfo(address, "SOL", name, symbol, "Helius", True)


def _from_jupiter(address):
    endpoints = (
        f"https://lite-api.jup.ag/tokens/v2/search?query={address}",
        f"https://tokens.jup.ag/token/{address}",
    )
    for endpoint in endpoints:
        try:
            data = _request_json(endpoint)
            candidates = data if isinstance(data, list) else [data]
            for token in candidates:
                if not isinstance(token, dict):
                    continue
                token_address = token.get("id") or token.get("address")
                if token_address != address:
                    continue
                name = _clean_text(token.get("name"), "Unknown Token")
                symbol = _clean_text(token.get("symbol"), "UNKNOWN")
                if name != "Unknown Token" or symbol != "UNKNOWN":
                    return TokenInfo(address, "SOL", name, symbol, "Jupiter")
        except (requests.RequestException, ValueError, TypeError):
            continue
    return None


def _solana_rpc_url():
    return os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")


def _from_solana_rpc(address):
    response = requests.post(
        _solana_rpc_url(),
        json={
            "jsonrpc": "2.0",
            "id": "token-lookup",
            "method": "getAccountInfo",
            "params": [address, {"encoding": "jsonParsed"}],
        },
        timeout=DEFAULT_TIMEOUT,
    )
    response.raise_for_status()
    account = (response.json().get("result") or {}).get("value")
    if not account or account.get("owner") not in SOL_TOKEN_PROGRAMS:
        return None

    parsed = ((account.get("data") or {}).get("parsed") or {})
    if parsed.get("type") != "mint":
        return None
    short = f"{address[:4]}…{address[-4:]}"
    return TokenInfo(address, "SOL", "SPL Token", short, "Solana RPC", True)


def _decode_abi_string(hex_value):
    if not isinstance(hex_value, str) or not hex_value.startswith("0x"):
        return None
    try:
        raw = bytes.fromhex(hex_value[2:])
        if not raw:
            return None
        if len(raw) == 32:
            return _clean_text(raw.rstrip(b"\x00").decode("utf-8"), None)
        if len(raw) >= 64:
            offset = int.from_bytes(raw[:32], "big")
            if offset + 32 > len(raw):
                return None
            length = int.from_bytes(raw[offset : offset + 32], "big")
            value = raw[offset + 32 : offset + 32 + length]
            return _clean_text(value.decode("utf-8"), None)
    except (ValueError, UnicodeDecodeError):
        return None
    return None


def _eth_rpc_call(address, data):
    configured_url = os.getenv("ETH_RPC_URL", "").strip()
    rpc_urls = (configured_url,) if configured_url else (
        "https://ethereum-rpc.publicnode.com",
        "https://eth.llamarpc.com",
    )
    last_error = None
    for rpc_url in rpc_urls:
        try:
            response = requests.post(
                rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "id": "token-lookup",
                    "method": "eth_call",
                    "params": [{"to": address, "data": data}, "latest"],
                },
                timeout=DEFAULT_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            return payload.get("result") if not payload.get("error") else None
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
    raise requests.RequestException(f"All Ethereum RPC endpoints failed: {last_error}")


def _from_ethereum_rpc(address):
    name_raw = _eth_rpc_call(address, "0x06fdde03")
    symbol_raw = _eth_rpc_call(address, "0x95d89b41")
    name = _decode_abi_string(name_raw)
    symbol = _decode_abi_string(symbol_raw)
    if name or symbol:
        return TokenInfo(
            address,
            "ETH",
            name or "Unknown Token",
            symbol or "UNKNOWN",
            "Ethereum RPC",
            True,
        )

    # Some ERC-20 contracts omit name/symbol. Confirm token-like methods before
    # accepting the address and use a stable address label.
    decimals = _eth_rpc_call(address, "0x313ce567")
    total_supply = _eth_rpc_call(address, "0x18160ddd")
    if decimals not in (None, "0x") or total_supply not in (None, "0x"):
        short = f"{address[:6]}…{address[-4:]}"
        return TokenInfo(address, "ETH", "ERC-20 Token", short, "Ethereum RPC", True)
    return None


def _from_etherscan(address):
    api_key = os.getenv("ETHERSCAN_API_KEY", "").strip()
    if not api_key:
        return None
    data = _request_json(
        "https://api.etherscan.io/v2/api",
        params={
            "chainid": "1",
            "module": "token",
            "action": "tokeninfo",
            "contractaddress": address,
            "apikey": api_key,
        },
    )
    result = data.get("result")
    if data.get("status") != "1" or not result:
        return None
    token = result[0] if isinstance(result, list) else result
    return TokenInfo(
        address,
        "ETH",
        _clean_text(token.get("tokenName"), "Unknown Token"),
        _clean_text(token.get("symbol"), "UNKNOWN"),
        "Etherscan",
    )


def _from_coingecko(address):
    data = _request_json(
        f"https://api.coingecko.com/api/v3/coins/ethereum/contract/{address}"
    )
    name = _clean_text(data.get("name"), "Unknown Token")
    symbol = _clean_text(data.get("symbol"), "UNKNOWN")
    return TokenInfo(address, "ETH", name, symbol.upper(), "CoinGecko")


def resolve_token(address, chain="ETH"):
    """Resolve a mainnet token without requiring it to trade on a DEX."""
    chain = (chain or "ETH").upper()
    providers = (
        (_from_dexscreener, (address, chain)),
        (_from_pump_fun, (address,)),
        (_from_helius, (address,)),
        (_from_jupiter, (address,)),
        (_from_solana_rpc, (address,)),
    ) if chain == "SOL" else (
        (_from_dexscreener, (address, chain)),
        (_from_ethereum_rpc, (address,)),
        (_from_etherscan, (address,)),
        (_from_coingecko, (address,)),
    )

    for provider, args in providers:
        try:
            token = provider(*args)
            if token and token.found:
                return token
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            print(f"Token lookup provider {provider.__name__} failed: {exc}")

    return TokenInfo(address, chain, "Unknown Token", "UNKNOWN", "none")


def get_token_info(address, chain="ETH"):
    """Backward-compatible tuple API used by the bot's existing flows."""
    token = resolve_token(address, chain)
    return token.name, token.symbol
