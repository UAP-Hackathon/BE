import re

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from router import auth, user, role, admin, jobseeker, chat, cv

NGROK_REGEX = r"https://[a-z0-9-]+\.ngrok-free\.app"
LOCAL_REGEX = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"


def combined_regex(*patterns: str) -> str:
    return "|".join(f"({pattern})" for pattern in patterns if pattern)

app = FastAPI()

# Health check endpoint
@app.get("/ping")
def read_root():
    return {"v": "1"}

# Define allowed origins
origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://localhost:5175",
    "http://localhost:3000",
    "http://localhost:3001",
    "http://localhost:3002",
    "*"
]

# Add CORS middleware with proper configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_origin_regex=combined_regex(NGROK_REGEX, LOCAL_REGEX),
    allow_headers=[
        "Content-Type",
        "Authorization",
        "Accept",
        "Origin",
        "X-Requested-With",
        "SESSION",
        "Access-Control-Allow-Origin",
        "Access-Control-Allow-Credentials",
    ],
    expose_headers=[
        "Content-Type",
        "Authorization",
        "Access-Control-Allow-Origin",
        "Access-Control-Allow-Credentials",
    ],
    max_age=3600,
)

# Include routers
app.include_router(auth.router)
app.include_router(user.router)
app.include_router(role.router)
app.include_router(admin.router)
app.include_router(jobseeker.router)
app.include_router(chat.router)
app.include_router(cv.router)


allowed_origin_pattern = re.compile(combined_regex(NGROK_REGEX, LOCAL_REGEX))


@app.middleware("http")
async def enforce_origin_header(request, call_next):
    response = await call_next(request)
    origin = request.headers.get("origin")
    if origin and (origin in origins or allowed_origin_pattern.match(origin)):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Credentials"] = "true"
    return response

