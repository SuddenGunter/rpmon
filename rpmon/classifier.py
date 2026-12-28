"""YAMNet audio classifier running on LiteRT (TFLite)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np

from . import WINDOW_SAMPLES


def load_labels(model_path: Path) -> list[str]:
    """Read the label list embedded in the model's TFLite metadata (a zip)."""
    with zipfile.ZipFile(model_path) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".txt"))
        text = zf.read(name).decode("utf-8")
    return [line.strip() for line in text.splitlines() if line.strip()]


class YamnetClassifier:
    def __init__(self, model_path: Path, threads: int | None = None):
        from ai_edge_litert.interpreter import Interpreter

        model_path = Path(model_path)
        if not model_path.exists():
            raise FileNotFoundError(
                f"model not found at {model_path}; run scripts/fetch_model.sh"
            )
        self.labels = load_labels(model_path)
        self._interp = Interpreter(model_path=str(model_path), num_threads=threads)
        inp = self._interp.get_input_details()[0]
        if int(np.prod(inp["shape"])) != WINDOW_SAMPLES:
            self._interp.resize_tensor_input(inp["index"], [WINDOW_SAMPLES])
        self._interp.allocate_tensors()
        self._in = inp["index"]
        self._out = self._interp.get_output_details()[0]["index"]
        self._index = {name.lower(): i for i, name in enumerate(self.labels)}

    def index_of(self, label: str) -> int:
        try:
            return self._index[label.lower()]
        except KeyError:
            raise KeyError(f"unknown YAMNet label {label!r}") from None

    def scores(self, samples: np.ndarray) -> np.ndarray:
        """Class scores, shape (len(labels),), for one 0.975 s window."""
        if samples.shape != (WINDOW_SAMPLES,):
            raise ValueError(f"expected {WINDOW_SAMPLES} samples, got {samples.shape}")
        self._interp.set_tensor(self._in, samples.astype(np.float32, copy=False))
        self._interp.invoke()
        return np.asarray(self._interp.get_tensor(self._out)).reshape(-1)

    def top(self, scores: np.ndarray, k: int = 3) -> list[tuple[str, float]]:
        idx = np.argsort(scores)[::-1][:k]
        return [(self.labels[i], float(scores[i])) for i in idx]
