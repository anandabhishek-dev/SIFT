"""Hosted-only entrypoint. Local run.sh and the benchmark runner are unchanged."""
import os

from backend.api import app as core
from backend.engine.sample import samples
from backend.hosting_guard import HostedGuard

# Keep JavaScript rendering disabled for either hosted mode.
os.environ["INSPECT_JS_HOSTS"] = ""
app = HostedGuard(
    core,
    samples.keys(),
    mode=os.getenv("SIFT_HOSTED_MODE", "sample"),
    password=os.getenv("SIFT_DEMO_PASSWORD", ""),
    live_daily=int(os.getenv("SIFT_LIVE_REQUESTS_DAY", "30")),
)
