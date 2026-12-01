from pydantic import BaseModel, Field


class AttendanceOpenOut(BaseModel):
    open_until: str = Field(
        description="Türkiye yerel saatinde ISO 8601 zaman damgası, saat dilimi eki yok.",
        examples=["2026-11-30T14:30:00"],
    )


class AttendanceCloseOut(BaseModel):
    certificates_issued: int = Field(
        description="Bu işlemde oluşturulan sertifika sayısı, sıfır olabilir.",
        examples=[0],
    )


class AttendanceTokenOut(BaseModel):
    token: str
    expires_in: int = Field(
        description="Token geçerlilik süresi (saniye), varsayılan ayar 120.",
        examples=[120],
    )
    refresh_every: int = Field(
        description="Token yenileme aralığı (saniye).",
        examples=[60],
    )


class AttendanceMarkOut(BaseModel):
    attended: bool
    attended_at: str | None = Field(
        description="UTC cinsinden ISO 8601 zaman damgası, saat dilimi eki yok. Kayıt yoksa null.",
        examples=["2026-11-30T11:00:00.123456", None],
    )
