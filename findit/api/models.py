from pydantic import BaseModel, ConfigDict, Field


class Bootstrap(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ticket: str = Field(min_length=1, max_length=128)


class SessionGrant(BaseModel):
    csrf: str
    expires_in: int


class LiveHealth(BaseModel):
    status: str = "ok"
    api: int = 1


class ReadyHealth(BaseModel):
    state: str
    schema_version: int = Field(serialization_alias="schema")
    keyword: bool
    vector: bool
