from dataclasses import asdict, dataclass

import sounddevice as sd

from acoustics.config import AudioConfig
from acoustics.constants import DTYPE


@dataclass(frozen=True)
class DevicePair:
    input: dict
    output: dict

    def to_dict(self):
        return asdict(self)


def list_devices():
    apis = sd.query_hostapis()
    return [
        {"index": index, **dict(device), "host_api_name": apis[device["hostapi"]]["name"]}
        for index, device in enumerate(sd.query_devices())
    ]


def resolve_devices(config: AudioConfig):
    devices = list_devices()
    selected = {}
    for direction in ("input", "output"):
        name = getattr(config, f"{direction}_device")
        channel = getattr(config, f"{direction}_channel")
        matches = [
            device for device in devices
            if device["name"] == name
            and device["host_api_name"] == config.host_api
            and device[f"max_{direction}_channels"] > 0
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Expected one {direction} device named {name!r} on {config.host_api!r}; "
                f"found {len(matches)}. Run 'acoustics devices' and edit the profile."
            )
        device = matches[0]
        if channel > device[f"max_{direction}_channels"]:
            raise ValueError(f"{name!r} does not have {direction} channel {channel}")
        selected[direction] = device
    pair = DevicePair(**selected)
    sd.check_input_settings(
        device=pair.input["index"], channels=config.input_channel,
        dtype=DTYPE, samplerate=config.sample_rate,
    )
    sd.check_output_settings(
        device=pair.output["index"], channels=config.output_channel,
        dtype=DTYPE, samplerate=config.sample_rate,
    )
    return pair
