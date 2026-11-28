import os

DEFAULT_BANKING = "http://banking-api:8000/api"
DEFAULT_OCR = "http://ocr:8002"
DEFAULT_LLM = "https://gateway.keera.ch/api/v1"
DEFAULT_MODEL = "apertus-v1-5-8b"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or default).rstrip("/")


def banking_url() -> str:
    return _env("BANKING_API_BASE_URL", DEFAULT_BANKING)


def ocr_url() -> str:
    return _env("OCR_BASE_URL", DEFAULT_OCR)


def llm_url() -> str:
    return _env("LLM_BASE_URL", DEFAULT_LLM)


def llm_model() -> str:
    return _env("LLM_NAME", DEFAULT_MODEL)


def llm_key() -> str:
    return os.environ.get("LLM_API_KEY", "")
