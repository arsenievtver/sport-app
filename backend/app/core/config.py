from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "sport-app API"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+asyncpg://sport:sport@localhost:5433/sport_app"
    redis_url: str = "redis://localhost:6379/0"

    secret_key: str = "change-me-in-production"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30

    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:5176",
    ]
    cors_allow_origin_regex: str | None = None

    s3_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "minio"
    s3_secret_key: str = "miniosecret"
    s3_bucket: str = "sport-app"

    media_root: str = "uploads"
    avatar_size_px: int = 512
    avatar_jpeg_quality: int = 85

    whoop_client_id: str | None = None
    whoop_client_secret: str | None = None
    whoop_redirect_uri: str = "http://localhost:8000/api/v1/integrations/whoop/callback"
    athlete_app_url: str = "http://localhost:5173"

    # LogMeal: APICompanyToken — signup / управление пользователями (⚫ admin).
    logmeal_api_company_token: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LOGMEAL_API_COMPANY_TOKEN", "LOGMEAL_API_KEY"),
    )
    # LogMeal: APIUserToken — распознавание фото и калории (🔴 APIUser, напр. APIUser_Alex_19).
    logmeal_api_user_token: str | None = None
    logmeal_language: str = "eng"

    # Yandex Cloud Translate — кэш русских названий блюд LogMeal (EN → RU)
    yandex_translate_api_key: str | None = None
    yandex_translate_folder_id: str | None = None
    food_translation_source_lang: str = "en"
    food_translation_target_lang: str = "ru"
    logmeal_catalog_sync_max_age_days: int = 7

    # Yandex Foundation Models (embeddings + YandexGPT). Falls back to Translate key/folder.
    # API key needs scope yc.ai.foundationModels.execute.
    yandex_ai_api_key: str | None = None
    yandex_ai_folder_id: str | None = None
    yandex_gpt_model: str = "yandexgpt-lite/latest"
    # Empty means the same model as other drafts. Set a stronger model if the folder has it.
    yandex_gpt_guided_model: str = ""
    # emb://… model suffixes (256-dim)
    yandex_embedding_doc_model: str = "text-search-doc/latest"
    yandex_embedding_query_model: str = "text-search-query/latest"

    # Web Push (VAPID). Generate: python scripts/generate_vapid_keys.py
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str = "mailto:admin@athlete-app.ru"
    push_reminder_minutes_before: int = 60

    # Bearer for the Cursor MCP that writes guided workouts on this server.
    guided_workout_mcp_token: str | None = None
    # Coach profile this MCP token may see. Empty means MCP routes stay closed.
    guided_workout_mcp_coach_id: str | None = None
    # Coach and athlete assistant chats. Workout drafts stay on Yandex.
    deepseek_api_key: str | None = None
    deepseek_model: str = "deepseek-flash"

    @field_validator(
        "vapid_public_key",
        "vapid_private_key",
        "guided_workout_mcp_token",
        "guided_workout_mcp_coach_id",
        "deepseek_api_key",
        mode="before",
    )
    @classmethod
    def strip_secret(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().strip("'").strip('"').replace("\\n", "\n").strip()
            return cleaned or None
        return value


settings = Settings()
