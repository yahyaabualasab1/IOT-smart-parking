from fastapi import APIRouter, Depends, Request

from app.schemas.mqtt import DEVICES, DeviceConnectivity, MqttStatus
from app.security import read_access


router = APIRouter(prefix="/api/v1/mqtt", tags=["MQTT"], dependencies=[Depends(read_access)])


@router.get("/status", response_model=MqttStatus)
def status(request: Request):
    bridge = request.app.state.mqtt_bridge
    if bridge is not None:
        return bridge.status()
    return MqttStatus(enabled=False, broker_connected=False, devices={
        name: DeviceConnectivity(online=False, last_seen_at=None) for name in DEVICES
    })
