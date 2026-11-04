import json

from agentic_os import audio

SP = json.dumps({"SPAudioDataType": [{"_items": [
    {"_name": "MacBook Pro Microphone", "coreaudio_default_audio_input_device": "spaudio_yes",
     "coreaudio_device_transport": "coreaudio_device_type_builtin"},
    {"_name": "MacBook Pro Speakers", "coreaudio_default_audio_output_device": "spaudio_yes",
     "coreaudio_device_transport": "coreaudio_device_type_builtin"},
]}]})


def test_parse_volume_settings():
    t = "output volume:50, input volume:29, alert volume:100, output muted:false"
    assert audio.parse_volume_settings(t) == (50, False)
    assert audio.parse_volume_settings(t.replace("false", "true")) == (50, True)


def test_parse_default_output():
    assert audio.parse_default_output(SP) == ("MacBook Pro Speakers", "coreaudio_device_type_builtin")
    assert audio.parse_default_output("not json") == ("", "")
    assert audio.parse_default_output("[1]") == ("", "")
    assert audio.parse_default_output(json.dumps({"SPAudioDataType": [{"_items": [{"_name": "x"}]}]})) == ("", "")


def test_is_headphones():
    none = set()
    assert not audio.is_headphones("MacBook Pro Speakers", "coreaudio_device_type_builtin", none)
    assert not audio.is_headphones("eqMac", "coreaudio_device_type_usb", none)
    assert not audio.is_headphones("BlackHole 2ch", "coreaudio_device_type_virtual", none)
    assert audio.is_headphones("AirPods Pro", "coreaudio_device_type_bluetooth", none)
    assert audio.is_headphones("External Headphones", "coreaudio_device_type_builtin", none)
    assert audio.is_headphones("Desk DAC", "coreaudio_device_type_usb", {"Desk DAC"})


def test_load_extra_headphones(tmp_path):
    assert audio.load_extra_headphones(tmp_path) == set()
    (tmp_path / "kai").mkdir()
    (tmp_path / "kai" / "headphones.txt").write_text("Desk DAC\n\n Other  \n")
    assert audio.load_extra_headphones(tmp_path) == {"Desk DAC", "Other"}
