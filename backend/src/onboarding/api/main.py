"""FastAPI entry point (inbound adapter)."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from onboarding.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Client Onboarding Agent", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.env, "llm": settings.llm_provider}

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("onboarding.api.main:app", host="0.0.0.0", port=8000, reload=False)  # noqa: S104
