"""Load the TIGER-DnR *music* network (the part that estimates the music)."""
import json
import os

import torch
from safetensors.torch import load_file

from .tiger import TIGERDNR

SAMPLE_RATE = 44100  # the model's native rate

HERE = os.path.dirname(os.path.abspath(__file__))
PC_DIR = os.path.dirname(HERE)
DEFAULT_MODELS_DIR = os.path.join(PC_DIR, "models", "tiger-dnr")


def pick_device(prefer=None):
    if prefer:
        return torch.device(prefer)
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


# TIGER-DnR is three separate networks (dialogue / effects / music), each with 3 outputs; the
# output that is the network's own target: music net -> 0, effects net -> 1, dialogue net -> 2.
TARGET_INDEX = {"music": 0, "effect": 1, "dialog": 2}


def load_network(kind="music", models_dir=None, device=None):
    """Returns (network, device, target_index). network(x[B,1,T] float) -> [B,3,T]."""
    net, device = _load(kind, models_dir, device)
    return net, device, TARGET_INDEX[kind]


# A trial version of the music network (e.g. one being tried out while it is improved) is used by the player
# only while this file exists; delete it to go back to Normal. Training and Ear Check tools always use Normal.
TRIAL_WEIGHTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "trial-music.safetensors")


def load_app_network(models_dir=None, device=None):
    """For playback: like load_network("music"), but with the trial version's weights while TRIAL_WEIGHTS exists."""
    if not os.path.exists(TRIAL_WEIGHTS):
        return load_network("music", models_dir, device)
    key = ("music-trial", str(models_dir), str(device), os.path.getmtime(TRIAL_WEIGHTS))
    if key not in _NET_CACHE:
        import copy
        net, dev = _load("music", models_dir, device)
        trial = copy.deepcopy(net)
        trial.load_state_dict(load_file(TRIAL_WEIGHTS))
        for p in trial.parameters():
            p.requires_grad_(False)
        _NET_CACHE[key] = (trial.eval(), dev)
        print("music model: TRIAL version (" + TRIAL_WEIGHTS + ")", flush=True)
    net, dev = _NET_CACHE[key]
    return net, dev, TARGET_INDEX["music"]


def load_music_model(models_dir=None, device=None):
    """Returns (network, device). network(x[B,1,T] float) -> [B,3,T]; source 0 is music."""
    return _load("music", models_dir, device)


_NET_CACHE = {}


def _load(kind, models_dir=None, device=None):
    key = (kind, str(models_dir), str(device))
    if key not in _NET_CACHE:
        _NET_CACHE[key] = _load_uncached(kind, models_dir, device)
    return _NET_CACHE[key]


def _load_uncached(kind, models_dir=None, device=None):
    models_dir = models_dir or DEFAULT_MODELS_DIR
    cfg_path = os.path.join(models_dir, "config.json")
    weights = os.path.join(models_dir, "model.safetensors")
    if not (os.path.exists(cfg_path) and os.path.exists(weights)):
        raise FileNotFoundError(
            f"Model files not found in {models_dir}. Run  python setup_pc.py  to download them.")
    full = TIGERDNR(**json.load(open(cfg_path)))
    full.load_state_dict(load_file(weights))
    net = getattr(full, kind).eval()  # only the one network we need goes to the GPU
    device = pick_device(device)
    net.to(device)
    for p in net.parameters():
        p.requires_grad_(False)
    return net, device
