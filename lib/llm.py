"""llm.py — the only place that talks to the local language models (through the LLM gateway).

Two models (see config.LLM):
    "fast"     Qwen3.6, always loaded, answers in seconds, no thinking
    "careful"  Qwen3.8-27B, loads on demand, thinks first, ONE request at a time

Use chat() for everything. It streams the answer so callers can show progress and cancel.
the LLM gateway answers HTTP 409 when the request would push out a busy model -> Busy is raised.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

import config


class LLMError(Exception):
    """The model could not answer (down, timed out, sent nothing)."""


class Busy(LLMError):
    """The model is busy right now - try the other model or try later."""


class Cancelled(LLMError):
    """The caller asked to stop."""


_careful_lock = threading.Lock()      # the careful model takes one request at a time


def chat(which, messages, max_tokens=None, temperature=None, on_progress=None, should_stop=None):
    """Ask model `which` ("fast" or "careful"). Returns {"text", "model", "seconds", "thinking"}.

    on_progress(phase, chars) is called while it streams: phase is "loading", "thinking" or "writing".
    should_stop() returning True aborts the request (raises Cancelled).
    """
    spec = config.LLM[which]
    if which == "careful":
        if not _careful_lock.acquire(blocking=False):
            raise Busy("the careful model is already writing something else")
        try:
            return _stream(spec, messages, max_tokens, temperature, on_progress, should_stop)
        finally:
            _careful_lock.release()
    return _stream(spec, messages, max_tokens, temperature, on_progress, should_stop)


def _stream(spec, messages, max_tokens, temperature, on_progress, should_stop):
    body = {"model": spec["model"], "messages": messages, "stream": True,
            "max_tokens": max_tokens or spec["max_tokens"],
            "temperature": spec["temperature"] if temperature is None else temperature}
    req = urllib.request.Request(config.LLM_URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Client": config.LLM_CLIENT})
    t0 = time.time()
    deadline = t0 + spec["timeout_s"]
    text, thinking, model = [], [], spec["model"]
    n_text = n_think = 0
    if on_progress:
        on_progress("loading", 0)
    try:
        with urllib.request.urlopen(req, timeout=spec["timeout_s"]) as r:
            for raw in r:
                if should_stop and should_stop():
                    raise Cancelled("stopped")
                if time.time() > deadline:
                    raise LLMError("the model took longer than %d minutes" % (spec["timeout_s"] // 60))
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    d = json.loads(payload)
                except ValueError:
                    continue
                if d.get("error"):
                    raise LLMError(str(d["error"])[:200])
                model = d.get("model") or model
                delta = ((d.get("choices") or [{}])[0].get("delta")) or {}
                if delta.get("reasoning_content"):
                    thinking.append(delta["reasoning_content"])
                    n_think += len(delta["reasoning_content"])
                    if on_progress:
                        on_progress("thinking", n_think)
                if delta.get("content"):
                    text.append(delta["content"])
                    n_text += len(delta["content"])
                    if on_progress:
                        on_progress("writing", n_text)
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        if e.code == 409:
            raise Busy("the model is busy with other work") from None
        raise LLMError("model server answered %d: %s" % (e.code, detail)) from None
    except (urllib.error.URLError, OSError) as e:
        raise LLMError("could not reach the model: %s" % str(getattr(e, "reason", e))[:160]) from None
    out = strip_thinking("".join(text))
    if not out:
        raise LLMError("the model sent back nothing")
    return {"text": out, "model": model, "seconds": round(time.time() - t0, 1), "thinking": n_think}


def strip_thinking(text):
    """Remove <think>…</think> blocks some models put in front of the answer."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text or "")
    if "</think>" in text:                       # opening tag was cut off
        text = text.split("</think>", 1)[1]
    return text.strip()


def extract_json(text):
    """Find the JSON object in a model answer. Returns (dict, None) or (None, error message).

    Tolerates markdown fences, text around the object and trailing commas.
    """
    t = strip_thinking(text)
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t.strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None, "no JSON object found in the answer"
    blob = t[a:b + 1]
    for candidate in (blob, re.sub(r",\s*([}\]])", r"\1", blob)):
        try:
            d = json.loads(candidate)
        except ValueError as e:
            err = "JSON does not parse: %s" % str(e)[:120]
            continue
        if isinstance(d, dict):
            return d, None
        err = "the answer is not a JSON object"
    return None, err


_LABEL = re.compile(r"^\s*(look|personality|description|title|logline|story|action|line|sound|voice)\s*:\s*", re.I)


def one_paragraph(text, n):
    """Tidy a short model answer into one plain paragraph of at most n characters."""
    t = _LABEL.sub("", strip_thinking(text))
    t = re.sub(r"[*_#`]+", "", t).strip().strip('"“”').strip()
    return re.sub(r"\s+", " ", t).strip()[:n]


def quick(system, user, temperature=0.8, max_tokens=900):
    """Short helper answer from the fast model (Enhance / Surprise / rewrite). Returns text."""
    r = chat("fast", [{"role": "system", "content": system}, {"role": "user", "content": user}],
             max_tokens=max_tokens, temperature=temperature)
    return r["text"]
