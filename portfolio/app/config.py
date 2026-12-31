from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Every field can be set with an environment variable of the same name."""

    database_url: str = "postgresql://portfolio:portfolio@localhost:5436/portfolio"
    nats_url: str = "nats://localhost:4225"
