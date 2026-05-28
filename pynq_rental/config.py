from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    mongo_uri: str = "mongodb://127.0.0.1:27017"
    mongo_db: str = "pynq_rental"
    jwt_secret: str = "change-this"
    access_token_expire_minutes: int = 720
    public_host: str = "127.0.0.1"
    api_port: int = 8000
    port_pool_start: int = 20100
    port_pool_end: int = 20999
    default_lease_minutes: int = 120

    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()
