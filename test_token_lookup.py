import unittest
from unittest.mock import patch

from token_lookup import TokenInfo, _decode_abi_string, resolve_token


class TokenLookupTests(unittest.TestCase):
    def test_decodes_dynamic_erc20_metadata(self):
        value = "Tether USD".encode()
        encoded = (
            (32).to_bytes(32, "big")
            + len(value).to_bytes(32, "big")
            + value.ljust(32, b"\x00")
        )
        self.assertEqual(_decode_abi_string("0x" + encoded.hex()), "Tether USD")

    def test_decodes_bytes32_metadata(self):
        encoded = b"USDT".ljust(32, b"\x00")
        self.assertEqual(_decode_abi_string("0x" + encoded.hex()), "USDT")

    @patch("token_lookup._from_solana_rpc")
    @patch("token_lookup._from_jupiter")
    @patch("token_lookup._from_helius")
    @patch("token_lookup._from_pump_fun")
    @patch("token_lookup._from_dexscreener")
    def test_solana_falls_back_when_not_on_dex(
        self, dex, pump, helius, jupiter, rpc
    ):
        dex.return_value = None
        pump.return_value = TokenInfo(
            "mint", "SOL", "Fresh Pump Token", "FRESH", "Pump.fun"
        )

        token = resolve_token("mint", "SOL")

        self.assertEqual(token.source, "Pump.fun")
        self.assertEqual(token.symbol, "FRESH")
        helius.assert_not_called()
        jupiter.assert_not_called()
        rpc.assert_not_called()

    @patch("token_lookup._from_coingecko")
    @patch("token_lookup._from_etherscan")
    @patch("token_lookup._from_ethereum_rpc")
    @patch("token_lookup._from_dexscreener")
    def test_ethereum_uses_on_chain_metadata(self, dex, rpc, etherscan, coingecko):
        dex.return_value = None
        rpc.return_value = TokenInfo(
            "0xtoken", "ETH", "On-chain Token", "CHAIN", "Ethereum RPC", True
        )

        token = resolve_token("0xtoken", "ETH")

        self.assertEqual(token.source, "Ethereum RPC")
        self.assertTrue(token.verified_on_chain)
        etherscan.assert_not_called()
        coingecko.assert_not_called()


if __name__ == "__main__":
    unittest.main()
