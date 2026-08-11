import unittest
from types import SimpleNamespace

from text_utils import telegram_user_label


class TelegramUserLabelTests(unittest.TestCase):
    def test_prefers_username(self):
        user = SimpleNamespace(
            username="alice", first_name="Alice", last_name="Smith", id=123
        )
        self.assertEqual(telegram_user_label(user), "@alice")

    def test_uses_first_and_last_name_without_username(self):
        user = SimpleNamespace(
            username=None, first_name="Alice", last_name="Smith", id=123
        )
        self.assertEqual(telegram_user_label(user), "Alice Smith")

    def test_uses_available_name_part(self):
        user = SimpleNamespace(username=None, first_name="Alice", last_name=None, id=123)
        self.assertEqual(telegram_user_label(user), "Alice")

    def test_falls_back_to_user_id(self):
        user = SimpleNamespace(username=None, first_name=None, last_name=None, id=123)
        self.assertEqual(telegram_user_label(user), "User 123")


if __name__ == "__main__":
    unittest.main()
