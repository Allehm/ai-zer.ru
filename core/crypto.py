"""
Шифрование и расшифровка токенов OAuth и интеграций.
Использует Fernet (AES-128-CBC) с ключом, производным от SECRET_KEY.
"""
from cryptography.fernet import Fernet
import base64, hashlib
from config.settings import settings

def _get_fernet() -> Fernet:
    # Генерируем 32-байтовый ключ из SECRET_KEY
    key = hashlib.sha256(settings.secret_key.encode()).digest()
    fernet_key = base64.urlsafe_b64encode(key)
    return Fernet(fernet_key)

_fernet = _get_fernet()

def encrypt(data: str) -> str:
    """Зашифровать строку. Возвращает base64-строку."""
    return _fernet.encrypt(data.encode()).decode()

def decrypt(token: str) -> str:
    """Расшифровать строку. Возвращает исходную строку."""
    return _fernet.decrypt(token.encode()).decode()