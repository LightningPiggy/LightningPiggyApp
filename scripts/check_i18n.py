"""Check the registered wallet catalogues with desktop Python."""
import ast
import json
from pathlib import Path
import re

APP = Path(__file__).resolve().parents[1] / "com.lightningpiggy.displaywallet"


def source_messages():
    messages = set()
    for path in (APP / "assets").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (getattr(key, "value", None) == "title" and isinstance(value, ast.Constant)
                            and value.value != "Nostr Wallet Connect"):
                        messages.add(value.value)
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in ("message", "tr", "_show_status", "WalletError"):
                text = node.args[0]
                if isinstance(text, ast.Constant) and isinstance(text.value, str):
                    messages.add(text.value)
    return messages


def placeholders(text):
    return re.findall(r"[{}]|%s|%", text)


def check():
    keys = source_messages()
    module = ast.parse((APP / "assets/piggy_i18n.py").read_text(encoding="utf-8"))
    languages = next(ast.literal_eval(node.value) for node in module.body
                     if isinstance(node, ast.Assign) and node.targets[0].id == "LANGUAGES")
    for _, code in languages:
        if code == "en":
            continue
        path = APP / "res/values" / (code + ".json")
        catalogue = json.loads(path.read_text(encoding="utf-8"))
        if catalogue.keys() != keys:
            raise ValueError(f"{code}: mismatched messages {catalogue.keys() ^ keys}")
        for key, value in catalogue.items():
            if not isinstance(value, str) or not value.strip() or placeholders(key) != placeholders(value):
                raise ValueError(f"{code}: invalid translation for {key!r}")
            if "{}" in key:
                value.format(*range(key.count("{}")))
            if "%s" in key:
                value % tuple(range(key.count("%s")))
    print(f"Checked {len(keys)} messages in {len(languages)} languages including English.")


if __name__ == "__main__":
    check()
