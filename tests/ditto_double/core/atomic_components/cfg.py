import pickle


def load_pkl(pkl):
    # The real module opens the configuration with an unrestricted pickle.load; the adapter replaces this.
    with open(pkl, "rb") as handle:
        return pickle.load(handle)


def parse_cfg(cfg_pkl, data_root, replace_cfg=None):
    return load_pkl(cfg_pkl)
