"""Inventory authored prompt text using a pinned local tokenizer file."""

import argparse
import json

from tokenizers import Tokenizer

from registry.registry import Registry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tokenizer_json", help="Path to a local tokenizer.json")
    args = parser.parse_args()
    tokenizer = Tokenizer.from_file(args.tokenizer_json)
    registry = Registry()
    latest = {}
    for prompt_id, version in registry.list():
        prompt = registry.get(prompt_id, version)
        text = "\n".join((prompt.system, prompt.instruction, prompt.output_format,
                          json.dumps(prompt.examples, ensure_ascii=False)))
        count = len(tokenizer.encode(text, add_special_tokens=False).ids)
        print(f"{prompt_id}@{version}\t{count}")
        parts = tuple(map(int, version.split(".")))
        if prompt_id not in latest or parts > latest[prompt_id][0]:
            latest[prompt_id] = (parts, count)
    total = sum(count for _, count in latest.values())
    print(f"Distinct prompts: {len(latest)} | Latest versions total: {total} tokens")
    return int(len(latest) < 4 or total < 4000 or any(count < 500 for _, count in latest.values()))


if __name__ == "__main__":
    raise SystemExit(main())
