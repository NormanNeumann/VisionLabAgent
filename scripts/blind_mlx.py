"""Offline, greedy, one-shot generation. Run in a separate environment with mlx-lm."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import time


def main():
    p = argparse.ArgumentParser()
    p.add_argument("requests", type=Path)
    p.add_argument("responses", type=Path)
    p.add_argument("--model", type=Path, required=True)
    args = p.parse_args()
    if not args.model.is_dir():
        p.error("Provide a local model directory")
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx_lm
    from mlx_lm.sample_utils import make_sampler

    weights = list(args.model.glob("*.safetensors"))
    if not weights:
        p.error("Expected local safetensors weights")
    hashes = {}
    for path in sorted(args.model.iterdir()):
        if path.suffix in (".json", ".safetensors", ".jinja", ".txt"):
            with path.open("rb") as f:
                hashes[path.name] = hashlib.file_digest(f, "sha256").hexdigest()
    tasks = json.loads(args.requests.read_text())
    args.responses.mkdir(mode=0o700)
    (args.responses / "runtime.json").write_text(
        json.dumps(
            dict(
                model=args.model.name,
                mlx_lm=mlx_lm.__version__,
                hashes=hashes,
                temperature=0,
                requests_hash=hashlib.sha256(args.requests.read_bytes()).hexdigest(),
            ),
            indent=2,
        )
    )
    model, tokenizer = mlx_lm.load(
        str(args.model.resolve()), tokenizer_config={"trust_remote_code": False}
    )
    for i, task in enumerate(tasks):
        path = args.responses / f"{i:03d}.json"
        start = time.monotonic()
        record = dict(id=task["id"])
        try:
            prompt = tokenizer.apply_chat_template(
                task["messages"], tokenize=False, add_generation_prompt=True
            )
            chunks = []
            for part in mlx_lm.stream_generate(
                model,
                tokenizer,
                prompt,
                max_tokens=task["limit"],
                sampler=make_sampler(temp=0.0),
            ):
                chunks.append(part.text)
            record.update(
                text="".join(chunks),
                input_tokens=part.prompt_tokens,
                output_tokens=part.generation_tokens,
                finish=part.finish_reason,
            )
        except Exception as exc:
            record.update(error=type(exc).__name__, text="")
        record["seconds"] = round(time.monotonic() - start, 3)
        with path.open("x") as f:
            json.dump(record, f, ensure_ascii=False)
        print(
            i + 1,
            len(tasks),
            record.get("error", record.get("finish")),
            record["seconds"],
            flush=True,
        )


if __name__ == "__main__":
    main()
