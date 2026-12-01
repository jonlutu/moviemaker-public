"""s3sig.py — a tiny S3 client (AWS "Signature Version 4") with the standard library only.

The Runpod network volume can be read like an S3 bucket. This file signs the requests itself
(no boto3) and does exactly three things:
    download(key, dest)   GET one object into a file
    exists(key)           HEAD one object -> its size in bytes, or None
    delete(key)           DELETE one object - ONLY keys that pass own_output_key(): outputs/<job>/<file>

sign() is a pure function and is unit-tested against Amazon's published examples
(tests/test_s3sig.py), so a future change cannot silently break it.
"""
import datetime
import hashlib
import hmac
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import config

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
# The only objects this app may delete: one finished video inside outputs/<runpod job id>/.
OWN_KEY_RE = re.compile(r"\Aoutputs/[A-Za-z0-9-]{8,80}/[A-Za-z0-9._-]{1,120}\.(mp4|webm|mov)\Z")


class S3Error(Exception):
    pass


def _hmac(key, text):
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def _quote(s, safe="-_.~"):
    return urllib.parse.quote(s, safe=safe)


def sign(method, url, region, access_key, secret_key, headers=None, now=None, payload_hash=EMPTY_SHA256,
         service="s3"):
    """Return the complete header dict for one signed request.

    method: "GET" / "HEAD" / "DELETE".  url: full https URL (query string allowed).
    headers: extra headers to send AND sign (e.g. {"Range": "bytes=0-9"}).
    now: a datetime (UTC) - only tests pass it.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    day = now.strftime("%Y%m%d")
    parts = urllib.parse.urlsplit(url)
    out = {k: str(v).strip() for k, v in (headers or {}).items()}
    out.update({"Host": parts.netloc, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date})
    canon_headers = sorted((k.lower(), " ".join(v.split())) for k, v in out.items())
    signed = ";".join(k for k, _v in canon_headers)
    query = sorted(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    canon_query = "&".join("%s=%s" % (_quote(k), _quote(v)) for k, v in query)
    canon_path = _quote(urllib.parse.unquote(parts.path) or "/", safe="/-_.~")
    canonical = "\n".join([method, canon_path, canon_query,
                           "".join("%s:%s\n" % kv for kv in canon_headers), signed, payload_hash])
    scope = "%s/%s/%s/aws4_request" % (day, region, service)
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = _hmac(_hmac(_hmac(_hmac(("AWS4" + secret_key).encode(), day), region), service), "aws4_request")
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    out["Authorization"] = "AWS4-HMAC-SHA256 Credential=%s/%s,SignedHeaders=%s,Signature=%s" % (
        access_key, scope, signed, signature)
    return out


def own_output_key(key):
    """True only for outputs/<job id>/<video file> - the one kind of object delete() accepts."""
    return isinstance(key, str) and bool(OWN_KEY_RE.match(key)) and ".." not in key


# ───────────── the Runpod volume ─────────────
def _keys():
    """(access key, secret key) from the env file. Values are never logged."""
    env = {}
    try:
        with open(os.path.expanduser(config.RUNPOD["s3_env_file"]), encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    env[k.replace("export ", "").strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    if not env.get("AWS_ACCESS_KEY_ID") or not env.get("AWS_SECRET_ACCESS_KEY"):
        raise S3Error("the Runpod S3 key file is missing or incomplete (%s)" % config.RUNPOD["s3_env_file"])
    return env["AWS_ACCESS_KEY_ID"], env["AWS_SECRET_ACCESS_KEY"]


def _url(key):
    return "%s/%s/%s" % (config.RUNPOD["s3_endpoint"], config.RUNPOD["volume"], _quote(key, safe="/-_.~"))


def _open(method, key, timeout):
    access, secret = _keys()
    url = _url(key)
    headers = sign(method, url, config.RUNPOD["s3_region"], access, secret)
    headers.pop("Host")                                 # urllib adds the same Host header itself
    headers["User-Agent"] = "curl/8.0"                  # plain client name; the default python one can be refused
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise S3Error("the Runpod volume answered %d for %s" % (e.code, method)) from None
    except (urllib.error.URLError, OSError) as e:
        raise S3Error("could not reach the Runpod volume: %s" % str(getattr(e, "reason", e))[:120]) from None


def exists(key):
    """Size in bytes of an object, or None when it is not there."""
    r = _open("HEAD", key, 60)
    if r is None:
        return None
    with r:
        return int(r.headers.get("Content-Length") or 0)


def download(key, dest, timeout=600):
    """GET one object into dest (written to dest + '.part' first). Returns the number of bytes."""
    r = _open("GET", key, timeout)
    if r is None:
        raise S3Error("the video is not on the Runpod volume (%s)" % key)
    n = 0
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        with r, open(dest + ".part", "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                n += len(chunk)
            want = r.headers.get("Content-Length")
        if want is not None and int(want) != n:
            raise S3Error("the download stopped early (%d of %s bytes)" % (n, want))
    except OSError as e:
        raise S3Error("the download failed: %s" % str(e)[:120]) from None
    os.replace(dest + ".part", dest)
    return n


def delete(key):
    """Delete one of this app's own output videos. Refuses every other key."""
    if not own_output_key(key):
        raise S3Error("refusing to delete %r: not one of this app's output videos" % key)
    r = _open("DELETE", key, 60)
    if r is not None:
        r.close()
    return True
