import json
import os
import re
from typing import Literal
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, ValidationError


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["lookup", "cancel", "clarify"]
    line_id: str | None


def matches(request, items):
    words = request.lower().strip().rstrip(".!?")
    match = re.fullmatch(
        r"(?:please )?cancel (?:the |my )?([a-z0-9]+(?: [a-z0-9]+)?)(?: only)?", words
    )
    if not match:
        return []
    term = match[1].removesuffix(" only")
    return [
        r["line_id"]
        for r in items
        if term
        in (
            r["line_id"].lower(),
            r["item_type"].lower(),
            f"{r['color']} {r['item_type']}".lower(),
        )
    ]


def local_call(messages):
    schema = Proposal.model_json_schema()
    if len(messages) == 2:
        schema["properties"]["action"] = {"type": "string", "enum": ["lookup"]}
        schema["properties"]["line_id"] = {"type": "null"}
    payload = {
        "model": os.environ["MODEL_ID"],
        "messages": messages,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0, "seed": 7, "num_predict": 80, "num_ctx": 2048},
    }
    req = Request(
        os.environ["MODEL_URL"].rstrip("/") + "/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=45) as response:
        return json.load(response)["message"]["content"]


def interpret(request, lookup, model="scripted", call=None):
    messages = [
        {
            "role": "system",
            "content": "First request lookup with null line_id. After receiving the customer's item list, propose cancel with the unique requested line_id, or clarify with null. Only support cancellations.",
        },
        {"role": "user", "content": request},
    ]
    items = None
    tools = 0
    invalid = 0
    for calls in range(1, 5):
        selected = matches(request, items) if items is not None else []
        try:
            if call is not None or model == "local":
                raw = (call or local_call)(messages)
            else:
                raw = json.dumps(
                    {
                        "action": "lookup"
                        if items is None
                        else "cancel"
                        if len(selected) == 1
                        else "clarify",
                        "line_id": selected[0] if len(selected) == 1 else None,
                    }
                )
            proposal = Proposal.model_validate_json(raw)
            if (proposal.action == "cancel") != (proposal.line_id is not None):
                raise ValueError("Invalid action parameters")
        except (ValidationError, ValueError):
            invalid += 1
            if invalid == 2:
                break
            messages.append(
                {"role": "user", "content": "Return a valid action and line_id."}
            )
            continue
        except (OSError, KeyError):
            break
        if proposal.action == "lookup":
            tools += 1
            items = lookup()
            messages.extend(
                [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": "lookup result: " + json.dumps(items)},
                ]
            )
            continue
        if proposal.action == "cancel" and selected == [proposal.line_id]:
            return {"line": proposal.line_id, "calls": calls, "tools": tools}
        break
    return {"line": None, "calls": calls, "tools": tools}
