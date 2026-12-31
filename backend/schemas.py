from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserCreate(BaseModel):
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def bounded(cls, value):
        if len(value.encode()) > 72:
            raise ValueError("Password exceeds 72 bytes")
        return value


class UserLogin(UserCreate):
    pass


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    checksum: str | None = None
    original_name: str
    mime_type: str | None = None
    extension: str | None = None
    size: int | None = None
    created_at: datetime


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: int = Field(800, ge=1, le=4096)
    height: int = Field(600, ge=1, le=4096)
    thumbnail: int = Field(200, ge=16, le=1024)
    quality: int = Field(45, ge=10, le=95)
    scale: float = Field(2, ge=0.5, le=3)


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: Parameters = Field(default_factory=Parameters)

    @field_validator("operations")
    @classmethod
    def distinct(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate operations")
        return value

    file_id: int = Field(gt=0, le=2147483647)
    operations: list[str] = Field(max_length=3)
    priority: str = Field("NORMAL", max_length=16)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_id: int
    operations: list[str]
    priority: str
    parameters: Parameters
    status: str
    progress: float
    retry_at: datetime | None = None
    max_retries: int
    retry_count: int
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    file_name: str | None = None
    result_metadata: dict | None = None
    created_at: datetime
    download_url: str | None = None
