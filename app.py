import os
import secrets

from dotenv import load_dotenv
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Header
from fastapi.responses import FileResponse
from mijiaAPI import mijiaAPI, mijiaDevice
from devices import (
    PropertySwitchDevice,
    PropertySensorDevice,
    find_state_property,
    get_device_properties,
)
from pydantic import BaseModel
from threading import Thread, Lock
from mijiaAPI.errors import LoginError

load_dotenv()
API_KEY = os.environ.get("SCENETAP_API_KEY")
API_RELEASE_DATE = "2026-12-19"

if not API_KEY:
    raise RuntimeError("SCENETAP_API_KEY environment variable is not set")


def verify_api_key(x_api_key: str = Header()):
    if not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",
        )


public_router = APIRouter()

api_router = APIRouter(dependencies=[Depends(verify_api_key)])

tags_metadata = [
    {
        "name": "General",
    },
    {
        "name": "Authentication",
        "description": "Xiaomi Home account authentication.",
    },
    {
        "name": "Devices",
        "description": "Discover and control online Xiaomi Home devices.",
    },
    {
        "name": "Scenes",
        "description": "Retrieve and execute Xiaomi Home scenes.",
    },
    {
        "name": "Sensors",
        "description": "Retrieve measurements from supported sensors.",
    },
]

app = FastAPI(
    title="SceneTap API",
    summary="Self-hosted API for controlling Xiaomi Home devices and scenes.",
    description="""
        A lightweight, self-hosted backend for **SceneTap**, connecting your
        Amazfit smartwatch to Xiaomi Home.

        ## Features

        - List online devices that support state control.
        - Turn supported devices on and off.
        - List and execute Xiaomi Home scenes.
        - Read temperature, humidity and battery data from supported sensors.

        ## Authentication

        Protected endpoints require an API key provided through the
        `X-API-Key` request header.

        Xiaomi Home account authentication is handled separately through
        the login endpoints.

        ## Notes

        Available devices and sensor properties depend on your Xiaomi Home
        account and the capabilities of individual devices.
                """,
    version="1.2.0",
    openapi_tags=tags_metadata,
    contact={
        "name": "Atanas Chebishev",
        "url": "https://chebishev.github.io/",
        "email": "atanas.chebishev@gmail.com",
    },
    license_info={
        "name": "MIT License",
        "identifier": "MIT",
    },
)

api = mijiaAPI()
login_lock = Lock()
login_state = {
    "status": "idle",
    "content": None,
    "error": None,
}


class DeviceStateRequest(BaseModel):
    state: bool


def get_online_devices_with_properties(api):
    devices = []

    for item in api.get_devices_list():
        if not item.get("isOnline"):
            continue

        properties = get_device_properties(api, item)
        state_property = find_state_property(item, properties)

        devices.append(
            {
                "item": item,
                "properties": properties,
                "state_property": state_property,
            }
        )

    return devices


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse("favicon.ico")


@public_router.get(
    "/",
    tags=["General"],
    summary="API information",
    description="Just in case you didn't hit the docs page.")
def read_root():
    return {
        "message": "Scene Tap API up and running",
        "api_version": app.version,
        "release_date": API_RELEASE_DATE,
    }


@api_router.post(
    "/login/qr",
    tags=["Authentication"],
    summary="Get QR login URL",
)
def start_qr_login():
    """
    Retrieve and convert the URL that will be used for QR login ot the Zepp app
    """
    with login_lock:
        if login_state["status"] == "waiting_for_scan":
            return {
                "status": login_state["status"],
                "content": login_state["content"],
            }

        login_state.update(
            {
                "status": "starting",
                "content": None,
                "error": None,
            }
        )

    try:
        login_data = api._get_qr_login_data()

        if login_data.get("refreshed"):
            login_state.update(
                {
                    "status": "authenticated",
                    "content": None,
                    "error": None,
                }
            )
            return {"status": "authenticated"}

        login_url = login_data["loginUrl"]

        # Convert QR Code link to normal link in order to be generated QR on the watch
        from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

        parsed = urlparse(login_data["qr"])
        query = parse_qs(parsed.query)

        content = urlunparse(
            (
                "https",
                "eu.account.xiaomi.com",
                "/longPolling/login",
                "",
                urlencode(
                    {
                        "ticket": query["ticket"][0],
                        "dc": query["dc"][0],
                        "sid": query["sid"][0],
                        "ts": query["ts"][0],
                    }
                ),
                "",
            )
        )

        login_state.update(
            {
                "status": "waiting_for_scan",
                "content": content,
                "error": None,
            }
        )

        def complete_login():
            try:
                api._complete_qr_login(login_data)
                login_state.update(
                    {
                        "status": "authenticated",
                        "content": None,
                        "error": None,
                    }
                )
            except Exception as exc:
                login_state.update(
                    {
                        "status": "failed",
                        "content": None,
                        "error": type(exc).__name__,
                    }
                )

        Thread(target=complete_login, daemon=True).start()

        return {
            "status": "waiting_for_scan",
            "content": content,
        }

    except Exception as exc:
        login_state.update(
            {
                "status": "failed",
                "content": None,
                "error": type(exc).__name__,
            }
        )
        raise HTTPException(
            status_code=502,
            detail="Could not start Xiaomi QR login",
        )


@api_router.get(
        "/login/status", 
        tags=["Authentication"],
        summary="Check login status")
def get_login_status():
    """
    Check if the account is already logged in"
    """
    return {
        "status": login_state["status"],
        "error": login_state["error"],
    }


@api_router.get(
    "/scenes",
    tags=["Scenes"],
    summary="Get all manual scenes",
)
def get_scenes():
    scenes = api.get_scenes_list()

    return {
        "items": [
            {
                "scene_id": scene["scene_id"],
                "name": scene["name"],
            }
            for scene in scenes
            if scene.get("enable") is True
        ]
    }


@api_router.get(
    "/devices",
    tags=["Devices"],
    summary="Get all online devices that support state control",
)
def get_devices():
    items = []

    for entry in get_online_devices_with_properties(api):

        item = entry["item"]
        state_property = entry["state_property"]

        if state_property is None:
            continue

        device = PropertySwitchDevice(
            api=api,
            did=item["did"],
            siid=state_property["siid"],
            piid=state_property["piid"],
        )

        items.append(
            {
                "did": item["did"],
                "name": item["name"],
                "model": item["model"],
                "state": device.get_state(),
            }
        )

    return {"items": items}


@api_router.get(
    "/sensors",
    tags=["Sensors"],
    summary="Get all online temperature and humidity sensors with basic data",
)
def get_sensors():
    sensors = []
    params = []

    sensor_names = {
        "temperature",
        "relative-humidity",
        "battery-level",
    }

    # Find all sensors
    for entry in get_online_devices_with_properties(api):

        item = entry["item"]

        if entry["state_property"] is not None:
            continue

        properties = entry["properties"]

        sensor_properties = [
            prop for prop in properties if prop.name in sensor_names and "r" in prop.rw
        ]

        if not any(
            prop.name in ("temperature", "relative-humidity")
            for prop in sensor_properties
        ):
            continue

        sensor = PropertySensorDevice(
            api,
            item["did"],
            sensor_properties,
        )

        sensors.append((item, sensor))
        params.extend(sensor.get_params())

    # Collect the sensors for batch request to the API
    results = api.get_devices_prop(params) if params else []

    # Formating the result
    items = []

    for item, sensor in sensors:
        items.append(
            {
                "did": item["did"],
                "name": item["name"],
                "model": item["model"],
                "data": sensor.get_data(results),
            }
        )

    return {"items": items}


@api_router.post(
    "/scenes/{scene_id}/run",
    tags=["Scenes"],
    summary="Run scene by ID",
)
def run_scene(scene_id: str):
    """
    Retrieve "scene_id" from scenes endpoint first
    """
    scenes = api.get_scenes_list()

    scene = next(
        (
            item
            for item in scenes
            if str(item.get("scene_id")) == scene_id and item.get("enable") is True
        ),
        None,
    )

    if scene is None:
        raise HTTPException(
            status_code=404,
            detail="Scene not found or disabled",
        )

    home_id = scene.get("home_id")

    if home_id is None:
        raise HTTPException(
            status_code=500,
            detail="Scene has no home_id",
        )

    try:
        success = api.run_scene(
            scene_id=scene_id,
            home_id=str(home_id),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        )

    if not success:
        raise HTTPException(
            status_code=502,
            detail="Scene execution failed",
        )

    return {
        "scene_id": scene_id,
        "name": scene.get("name"),
        "command_accepted": True,
    }


@api_router.post(
    "/devices/{did}/state",
    tags=["Devices"],
    summary="Change device state by ID",
)
def set_device_state(did: str, request: DeviceStateRequest):
    """
    Retrieve "did" from devices endpoint first
    """
    devices = api.get_devices_list()

    for item in devices:

        if item["did"] != did or not item.get("isOnline"):
            continue

        properties = get_device_properties(api, item)
        state_property = find_state_property(item, properties)

        if state_property is None:
            raise HTTPException(
                status_code=400,
                detail="Device does not support state control",
            )

        device = PropertySwitchDevice(
            api=api,
            did=item["did"],
            siid=state_property["siid"],
            piid=state_property["piid"],
        )

        try:
            device.set_state(request.state)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

        return {
            "did": did,
            "state": request.state,
            "command_accepted": True,
        }

    raise HTTPException(
        status_code=404,
        detail="Device not found or offline",
    )


app.include_router(public_router)
app.include_router(api_router)
