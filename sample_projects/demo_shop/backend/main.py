"""Tiny demo backend used to try out CodeGraph AI."""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from auth_service import authenticate

app = FastAPI()


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(request: LoginRequest) -> dict[str, str]:
    if not authenticate(request.username, request.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return {"message": "Welcome"}
