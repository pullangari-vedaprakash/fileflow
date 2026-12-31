"""Explicit Upstash check. Writes only disposable, random verification keys."""

import argparse
import logging
import secrets
import socket
from pathlib import Path
from urllib.parse import urlsplit

import redis
from dotenv import dotenv_values


def require(ok):
    if not ok:
        raise RuntimeError("Unexpected Redis result")


def verify(client):
    prefix = "ff-verify-" + secrets.token_hex(20)
    ready, delay, counter, cache, channel = [
        prefix + ":" + k for k in ("ready", "delay", "rate", "cache", "events")
    ]
    keys = [ready, delay, counter, cache]
    require(client.ping())
    print("Connection and PING passed")
    require(client.exists(*keys) == 0)
    try:
        # Expire even if the probe is interrupted during the pipeline.
        with client.pipeline(transaction=False) as p:
            p.zadd(ready, {"a": 1, "b": 2}).expire(ready, 90)
            p.zadd(delay, {"c": 3}).expire(delay, 90)
            p.set(cache, "ok", ex=90)
            p.execute()
        require(client.get(cache) == "ok")
        require(client.zpopmax(ready) == [("b", 2.0)])
        require(client.zrangebyscore(delay, "-inf", 3, start=0, num=64) == ["c"])
        require(list(client.zscan_iter(ready)) == [("a", 1.0)])
        require(client.zrem(delay, "c") == 1)
        print("Cache, pipeline, ordered pop, delayed range and reconciliation passed")
        script = """local n=redis.call('INCR',KEYS[1])
if n==1 then redis.call('EXPIRE',KEYS[1],60) end
return {n,redis.call('TTL',KEYS[1])}"""
        for n in (1, 2):
            count, ttl = client.eval(script, 1, counter)
            require(count == n and 0 < ttl <= 60)
        print("Atomic rate counter and TTL passed")
        with client.pubsub() as sub:
            sub.subscribe(channel)
            require((sub.get_message(timeout=5) or {}).get("type") == "subscribe")
            require(client.publish(channel, "probe") >= 1)
            require((sub.get_message(timeout=5) or {}).get("data") == "probe")
            print("Pub/Sub round trip passed")
    finally:
        client.delete(*keys)
        require(client.exists(*keys) == 0)
        print("Probe keys absent")


def main():
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--upstash", action="store_true")
    target.add_argument("--local", action="store_true")
    args = parser.parse_args()
    if args.local:
        url = "redis://127.0.0.1:56389/10"
    else:
        root = Path(__file__).resolve().parents[1]
        override = root / ".env.cloud-check"
        url = dotenv_values(
            override if override.exists() else root / ".env", interpolate=False
        )["REDIS_URL"]
        parsed = urlsplit(url)
        require(
            parsed.scheme == "rediss"
            and parsed.hostname
            and parsed.hostname.endswith(".upstash.io")
            and parsed.password
            and not parsed.query
            and not parsed.fragment
            and parsed.path in ("", "/", "/0")
        )
        socket.getaddrinfo(parsed.hostname, parsed.port or 6379)
        print("Upstash DNS passed")
    options = (
        {"ssl_cert_reqs": "required", "ssl_check_hostname": True}
        if args.upstash
        else {}
    )
    with redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=7,
        socket_connect_timeout=5,
        **options,
    ) as client:
        verify(client)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - do not expose provider diagnostics
        print("Verification stopped", type(exc).__name__, getattr(exc, "errno", None))
        raise SystemExit(1) from None
