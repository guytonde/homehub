from fastapi import FastAPI

app = FastAPI(title="Family Hub messaging")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "messaging"}
