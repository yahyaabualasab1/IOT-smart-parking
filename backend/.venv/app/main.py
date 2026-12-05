
from fastapi import FastAPI

app = FastAPI(
    title="Smart Parking Management System",
    description="IoT-based Smart Parking Management API",
    version="1.0.0"
)

@app.get("/")
def home():
    return {
        "message": "Welcome to Smart Parking Management System"
    }

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "smart-parking-backend",
        "version": "1.0.0"
    }
