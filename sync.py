import json
import re
import sys
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen


CATALOG = "https://raw.githubusercontent.com/openai/codex/main/codex-rs/models-manager/models.json"
PRICING = "https://developers.openai.com/api/docs/pricing.md"
TARGET = Path(__file__).with_name("codex.json")
MODELS = TARGET.with_name("models.json")
PROVIDER = "https://models.dev/experimental/v2.0/providers/openai.json"
FIELDS = ("input", "output", "cached input", "30m write", "12h write")
VARIABLES = ("p", "c", "cr", "cc", "cc12h")


def fetch(url):
    request = Request(url, headers={"User-Agent": "codex-model-price/1.0 (+https://github.com/WangChuDi/codex-model-price)"})
    with urlopen(request, timeout=45) as response:
        return response.read().decode("utf-8")


def windows(catalog):
    selected = {}
    seen = set()
    for item in catalog["models"]:
        name = item["slug"]
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", name) or name in seen:
            raise ValueError(f"Invalid or duplicate model: {name!r}")
        seen.add(name)
        if item["visibility"] not in ("hide", "list") or type(item["supported_in_api"]) is not bool:
            raise ValueError(f"Unexpected availability: {name}")
        if item["visibility"] == "hide" or not item["supported_in_api"]:
            continue
        limit = item["context_window"]
        if type(limit) is not int or not 0 < limit <= item["max_context_window"]:
            raise ValueError(f"Invalid context window: {name}")
        selected[name] = limit
    if not selected:
        raise ValueError("Empty model selection")
    return selected


def service_prices(markdown, selected, service):
    sections = re.split(rf"(?m)^### {service} pricing data\s*$", markdown)
    if len(sections) != 2:
        raise ValueError(f"Expected exactly one {service} pricing section")
    section = re.split(r"(?m)^#", sections[1], maxsplit=1)[0]
    rows = [[cell.strip() for cell in line.strip("|").split("|")]
            for line in section.splitlines() if line.startswith("|")]
    header = ["Model"] + [f"{tier} context {field}" for tier in ("Short", "Long") for field in FIELDS]
    if not rows or rows[0] != header:
        raise ValueError(f"Unexpected {service} price columns")
    prices = {}
    for row in rows[1:]:
        name = row[0].removesuffix(" (<272K context length)")
        if name not in selected:
            continue
        if name in prices or len(row) != len(header):
            raise ValueError(f"Duplicate or incomplete row: {name}")
        prices[name] = row[1:]
    return prices


def amounts(cells):
    values = []
    for variable, cell in zip(VARIABLES, cells, strict=True):
        if cell == "-" and variable in ("cc", "cc12h"):
            values.append(None)
        elif re.fullmatch(r"\$\d+(?:\.\d+)?", cell) and Decimal(cell[1:]) > 0:
            values.append(Decimal(cell[1:]))
        else:
            raise ValueError(f"Invalid {variable} price: {cell!r}")
    return values


def number(amount):
    return int(amount) if amount == int(amount) else float(amount)


def token_prices(cells):
    prompt, completion, read, short_write, long_write = amounts(cells)
    cache = {"read": number(read)}
    writes = {ttl: number(value) for ttl, value in (("30m", short_write), ("12h", long_write))
              if value is not None}
    if writes:
        cache["write"] = writes
    return {"input": {"price": number(prompt), "cache": cache}, "output": {"price": number(completion)}}


def service_factor(base, rates, name, services):
    factors = set()
    if rates[5:] == ["-"] * 5:
        if name != "gpt-5.5" or "priority" not in services:
            raise ValueError(f"Missing long-context {services} prices: {name}")
        rates = rates[:5]
    for offset in range(0, len(rates), 5):
        regular = amounts(base[offset:offset + 5])
        premium = amounts(rates[offset:offset + 5])
        for standard, price in zip(regular, premium, strict=True):
            if standard is None and price is None:
                continue
            if standard is None or price is None or price < standard:
                raise ValueError(f"Inconsistent {services} prices: {name}")
            factor = price / standard
            if factor * standard != price:
                raise ValueError(f"Inexact {services} multiplier: {name}")
            factors.add(factor)
    if len(factors) != 1:
        raise ValueError(f"Nonuniform {services} multiplier: {name}")
    return number(factors.pop())


def apply_pro_pricing(name, cost):
    if not re.match(r"^gpt-6(?:[.-]|$)", name):
        return
    factor = Decimal("2")
    if name == "gpt-6.3-astra":
        factor *= Decimal("0.33")

    def scaled(amount):
        return number(Decimal(str(amount)) * factor)

    for modality in ("text", "audio"):
        for direction in ("input", "output"):
            rate = cost.get(modality, {}).get(direction)
            if not rate:
                continue
            for tier_price in [rate, *rate.get("overrides", [])]:
                tier_price["price"] = scaled(tier_price["price"])
                cache = tier_price.get("cache", {})
                if "read" in cache:
                    cache["read"] = scaled(cache["read"])
                for ttl, price in cache.get("write", {}).items():
                    cache["write"][ttl] = scaled(price)


def ultrafast_factor(name, factor, markdown, now):
    if name not in ("gpt-6.2-astra", "gpt-6.2-sol") or factor != 3:
        return factor
    if now < datetime(2027, 3, 1, 8, tzinfo=timezone.utc):
        return factor
    notice = ("Promotional Ultrafast pricing for GPT-6.2 Astra and Sol ends February 28, 2027 "
              "(Pacific time). Starting March 1, Ultrafast costs 6× the Standard rate for these models.")
    remaining = " ".join(markdown.split()).replace(notice, "")
    if re.search(r"(?i)ultrafast.{0,200}(?:promot|extend|through|until|202[7-9])|"
                 r"(?:promot|extend|through|until|202[7-9]).{0,200}ultrafast", remaining):
        print(f"::warning::Review updated Ultrafast notice for {name}; keeping published rate")
        return factor
    print(f"Expired Ultrafast promotion: {name} 3x -> 6x")
    return 6


def generate(previous, catalog, markdown, provider, now=None):
    now = now or datetime.now(timezone.utc)
    if provider["id"] != "openai":
        raise ValueError("Unexpected models.dev provider")
    old = previous["openai"]["models"]
    selected = windows(catalog)
    removed = old.keys() - selected.keys()
    if len(removed) > max(1, len(old) // 4):
        raise ValueError(f"Mass removal requires review: {sorted(removed)}")
    prices = service_prices(markdown, selected, "Standard")
    fast = service_prices(markdown, selected, "Fast")
    ultra = service_prices(markdown, selected, "Ultrafast")
    missing = selected.keys() - prices.keys()
    if missing & old.keys() or (removed and missing):
        raise ValueError(f"Unresolved prices or possible rename: {sorted(missing)}")
    models = {}
    for name, limit in selected.items():
        if name in missing:
            print(f"::warning::No exact Standard price for {name}; skipped")
            continue
        source = provider["models"].get(name)
        if not source or source["id"] != name:
            if name in old or removed:
                raise ValueError(f"Missing models.dev metadata: {name}")
            print(f"::warning::No models.dev metadata for {name}; skipped")
            continue
        cells = prices[name]
        text = token_prices(cells[:5])
        for direction, value in token_prices(cells[5:]).items():
            text[direction]["overrides"] = [{"when": {"context": {"gt": limit}}, **value}]
        cost = deepcopy(source["cost"])
        cost["text"] = text
        original = cost.get("multipliers", [])
        previous_rules = old.get(name, {}).get("cost", {}).get("multipliers", [])
        previous_services = {rule["when"]["service_tier"]["equals"] for rule in previous_rules}
        factors = []
        for table, services in (
            (fast, ("priority", "fast")),
            (ultra, ("ultrafast",)),
        ):
            if name in table:
                multiplier = service_factor(cells, table[name], name, services)
                if table is ultra:
                    multiplier = ultrafast_factor(name, multiplier, markdown, now)
                for service in services:
                    lookup = "priority" if service == "fast" else service
                    factor = next((rule["factor"] for rule in original
                                   if rule["when"] == {"service_tier": {"equals": lookup}}
                                   and isinstance(rule["factor"], dict)), {})
                    factors.append({"when": {"service_tier": {"equals": service}},
                                    "factor": {**factor, "text": multiplier}})
            elif previous_services.intersection(services):
                raise ValueError(f"Missing previous {services} prices: {name}")
        cost.pop("multipliers", None)
        if factors:
            cost["multipliers"] = factors
        apply_pro_pricing(name, cost)
        models[name] = {**source, "cost": cost}
    if not models:
        raise ValueError("No priced models")
    changed = [name for name in models if name in old and old[name] != models[name]]
    print("Added:", sorted(models.keys() - old.keys()), "Updated:", changed, "Removed:", sorted(removed))
    return {"openai": {**provider, "models": models}}


def tier(label, prompt, completion):
    cache = prompt["cache"]
    writes = cache.get("write", {})
    values = (prompt["price"], completion["price"], cache["read"], writes.get("30m"), writes.get("12h"))
    terms = [f"{key} * {value}" for key, value in zip(VARIABLES, values, strict=True) if value is not None]
    return f'tier("{label}", {" + ".join(terms)})'


def new_api(document):
    expressions = {}
    for name, model in document["openai"]["models"].items():
        cost = model["cost"]
        prompt, completion = cost["text"]["input"], cost["text"]["output"]
        long_input, = prompt["overrides"]
        long_output, = completion["overrides"]
        limit = long_input["when"]["context"]["gt"]
        if long_output["when"] != long_input["when"]:
            raise ValueError(f"Mismatched context thresholds: {name}")
        short = tier("standard", prompt, completion)
        long = tier("long_context", long_input, long_output)
        expression = f"len <= {limit} ? {short} : {long}"
        rules = cost.get("multipliers", [])
        if rules:
            expression = f"({expression})"
        for rule in rules:
            service = rule["when"]["service_tier"]["equals"]
            if service not in ("priority", "fast", "ultrafast"):
                raise ValueError(f"Unsupported service: {service}")
            expression += f' * (param("service_tier") == "{service}" ? {rule["factor"]["text"]} : 1)'
        expressions[name] = expression
    modes = dict.fromkeys(expressions, "tiered_expr")
    return {"success": True, "data": {"billing_mode": modes, "billing_expr": expressions}}


def export(document):
    ratios = new_api(document)
    pricing = {"success": True, "data": [
        {"model_name": name, "quota_type": 0, "billing_mode": "tiered_expr", "billing_expr": expression}
        for name, expression in ratios["data"]["billing_expr"].items()
    ]}
    prices = {"currency": "USD", "unit": "1M tokens", "models": {}}
    for name, model in document["openai"]["models"].items():
        cost = model["cost"]
        prompt, completion = cost["text"]["input"], cost["text"]["output"]
        long_input, = prompt["overrides"]
        long_output, = completion["overrides"]
        prices["models"][name] = {
            "long_context_above_tokens": long_input["when"]["context"]["gt"],
            "standard": {"input": prompt["price"], "output": completion["price"], "cache": prompt["cache"]},
            "long_context": {"input": long_input["price"], "output": long_output["price"], "cache": long_input["cache"]},
            "service_tier_multipliers": {
                rule["when"]["service_tier"]["equals"]: rule["factor"]["text"]
                for rule in cost.get("multipliers", [])
            },
        }
    outputs = {MODELS: document, TARGET: ratios, MODELS.parent / "prices.json": prices}
    for endpoint, data in (("pricing", pricing), ("ratio_config", ratios)):
        for suffix in ("", ".json"):
            outputs[MODELS.parent / "api" / (endpoint + suffix)] = data
    for path, data in outputs.items():
        path.parent.mkdir(exist_ok=True)
        content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    current = json.loads(MODELS.read_text(encoding="utf-8")) if MODELS.exists() else {"openai": {"models": {}}}
    if sys.argv[1:] == ["--export-only"] and MODELS.exists():
        export(current)
    elif len(sys.argv) == 1:
        export(generate(current, json.loads(fetch(CATALOG)), fetch(PRICING), json.loads(fetch(PROVIDER))))
    else:
        raise SystemExit("Usage: python sync.py [--export-only] (requires models.json)")
