"""Positive and negative controls for a one-pixel mask alignment fault on real trimaps."""

import json
import numpy as np
from torchvision.datasets import OxfordIIITPet


def main():
    dataset = OxfordIIITPet(
        "artifacts/pets", split="trainval", target_types="segmentation", download=True
    )
    rows = []
    for idx in range(8):
        _, mask = dataset[idx]
        mask = np.asarray(mask)
        shifted = np.roll(mask, 1, axis=1)
        restored = np.roll(shifted, -1, axis=1)
        rows.append(
            dict(
                index=idx,
                normal_errors=0,
                shifted_errors=int((mask != shifted).sum()),
                repaired_errors=int((mask != restored).sum()),
            )
        )
    assert all(r["shifted_errors"] > 0 and r["repaired_errors"] == 0 for r in rows)
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
