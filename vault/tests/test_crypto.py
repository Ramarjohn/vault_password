from cryptography.fernet import Fernet
from django.test import TestCase, override_settings

from vault.services.crypto import decrypt, encrypt


TEST_KEY = Fernet.generate_key().decode('utf-8')


@override_settings(VAULT_ENCRYPTION_KEY=TEST_KEY)
class CryptoTests(TestCase):
    def test_encrypt_decrypt_roundtrip(self):
        secret = 's3cr3t-pass'
        token = encrypt(secret)
        self.assertNotEqual(token, secret)
        self.assertEqual(decrypt(token), secret)
