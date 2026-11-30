"""Write synthetic checkpoints for the pipeline double (run with the engine interpreter)."""
import os
import pickle
import sys

import numpy as np
import torch

root, mode = sys.argv[1], sys.argv[2]
models = os.path.join(root, "checkpoints", "ditto_pytorch", "models")
os.makedirs(models, exist_ok=True)
os.makedirs(os.path.join(root, "checkpoints", "ditto_cfg"), exist_ok=True)
torch.save({"layer.weight": torch.ones(2, 2)}, os.path.join(models, "decoder.pth"))


class Marker:
    """Unpickling this writes a file: proof that a full pickle ran."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (open, (self.path, "w"))


config = {"base_cfg": {"x": np.arange(3, dtype=np.float32)}, "default_kwargs": {"emo": np.zeros((2, 2))}}
if mode == "evil_cfg":
    config["base_cfg"]["boom"] = Marker(os.path.join(root, "cfg-ran.txt"))
with open(os.path.join(root, "checkpoints", "ditto_cfg", "v0.4_hubert_cfg_pytorch.pkl"), "wb") as handle:
    pickle.dump(config, handle)
if mode == "evil_pth":
    torch.save({"boom": Marker(os.path.join(root, "pth-ran.txt"))}, os.path.join(models, "warp_network.pth"))
print("OK", mode)
