class PropertySwitchDevice:
    """
    Class for devices with "toggle" option
    """
    def __init__(self, api, did, siid, piid):
        self.api = api
        self.did = did
        self.siid = siid
        self.piid = piid

    def get_state(self) -> bool:
        result = self.api.get_devices_prop(
            {
                "did": self.did,
                "siid": self.siid,
                "piid": self.piid,
            }
        )

        if result.get("code") != 0:
            raise RuntimeError(f"Failed to read device state: {result}")

        value = result.get("value")

        if not isinstance(value, bool):
            raise RuntimeError(f"Unexpected device state: {result}")

        return value

    def set_state(self, state: bool) -> dict:
        result = self.api.set_devices_prop(
            {
                "did": self.did,
                "siid": self.siid,
                "piid": self.piid,
                "value": state,
            }
        )

        if result.get("code") != 0:
            raise RuntimeError(f"Failed to set device state: {result}")

        return result


    def turn_on(self) -> dict:
        return self.set_state(True)

    def turn_off(self) -> dict:
        return self.set_state(False)


class PropertySensorDevice:
    """
    Class for sensor devices - mostly temperature/humidity
    """
    def __init__(self, api, did, properties):
        self.api = api
        self.did = did
        self.properties = properties

    def get_params(self) -> list:
        return [
            {
                "did": self.did,
                **prop.method,
            }
            for prop in self.properties
        ]

    def get_data(self, results=None) -> dict:
        if results is None:
            results = self.api.get_devices_prop(self.get_params())

        # Group results by devices on batch request
        if results and isinstance(results[0], list):
            results = [
                result
                for group in results
                for result in group
            ]

        data = {}

        for result in results:
            if result.get("did") != self.did:
                continue

            if result.get("code") != 0:
                continue

            for prop in self.properties:
                if (
                    prop.method["siid"] == result["siid"]
                    and prop.method["piid"] == result["piid"]
                ):
                    data[prop.name] = {
                        "value": result.get("value"),
                        "updateTime": result.get("updateTime"),
                    }
                    break

        return data
        

from mijiaAPI import get_device_info
from mijiaAPI.devices import DevProp


def get_device_properties(api, item):
    dev_info = get_device_info(
        item["spec_type"],
        cache_path=api.auth_data_path.parent,
    )

    return [
        DevProp(prop_data)
        for prop_data in dev_info.get("properties", [])]


def find_state_property(item, properties):

    expected_name = (
        "on-2"
        if item["model"] == "chuangmi.plug.m1"
        else "on"
    )

    for prop in properties:
        if (
            prop.name == expected_name
            and prop.type == "bool"
            and prop.rw == "rw"
        ):
            return prop.method

    return None
