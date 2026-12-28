from langchain_openai import ChatOpenAI
from app.core.config import get_settings


def get_chat_model():
    settings = get_settings()
    if not settings.nvidia_api_key:
        return None
    return ChatOpenAI(
        model=settings.nvidia_model,
        api_key=settings.nvidia_api_key,
        base_url=settings.nvidia_base_url,
        temperature=0.2,
        timeout=30,
    )
