"""Busbar-only command line for the new Sinhala channel pilot."""

import argparse
import fcntl
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dashboard import serve, snapshot
from pilot import JOB_ID, bind_thumbnail, config, progress, queue, read, save, schedule, verify_inputs
from thumbnail import make_cover
from providers import Facebook, GOOGLE_SCOPES, YouTube, channel_identity, connect_youtube, secret_file


ROOT = Path(__file__).resolve().parents[2] / "runtime" / "sinhala-channel-lab"


def safe_error(error):
    if isinstance(error, (ValueError, RuntimeError)):
        return str(error)
    status = getattr(getattr(error, "resp", None), "status", None)
    return f"{type(error).__name__}" + (f" (HTTP {status})" if status else "")


def authorize(root, cfg, client_path, port):
    from google_auth_oauthlib.flow import InstalledAppFlow

    client = read(secret_file(client_path))
    settings = client.get("installed") or {}
    if (
        settings.get("auth_uri") != "https://accounts.google.com/o/oauth2/auth"
        or settings.get("token_uri") != "https://oauth2.googleapis.com/token"
    ):
        raise ValueError("Use the Google-issued Desktop OAuth client JSON")
    dest = Path(cfg["youtube"]["token_file"])
    if dest.exists():
        raise ValueError("Preserve the previous token and select a new lab token path for reauthorization")
    flow = InstalledAppFlow.from_client_config(client, GOOGLE_SCOPES, autogenerate_code_verifier=True)
    creds = flow.run_local_server(host="127.0.0.1", port=port, open_browser=False, prompt="consent")
    if not creds.refresh_token:
        raise ValueError("Google did not issue a refresh token")
    identity = channel_identity(connect_youtube(creds), cfg["youtube"]["channel_id"], cfg["youtube"]["handle"])
    save(dest, json.loads(creds.to_json()))
    print(identity["handle"] + " authorized")


def tick(root, cfg, *, run_jobs=True):
    now = datetime.now(timezone.utc)
    status = {"checked_at": now.isoformat()}
    clients = {}
    for name, factory in (("youtube", YouTube), ("facebook", Facebook)):
        try:
            client = factory(cfg[name])
            clients[name] = client
            status[name] = {"ok": True, "identity": client.identity}
        except Exception as error:
            status[name] = {"ok": False, "detail": safe_error(error)}
    save(root / "connections.json", status)
    if run_jobs and "youtube" in clients:
        def get_facebook():
            if "facebook" not in clients:
                raise ValueError("Sinhala SignalBrief Page connection is blocked")
            return clients["facebook"]

        for path in sorted((root / "jobs").glob("*/state.json")):
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    continue
                progress(path.parent, cfg, clients["youtube"], get_facebook, now)
            except Exception as error:
                row = read(path)
                row["detail"] = safe_error(error)
                save(path, row)
    return status


def job_dir(root, job):
    if not JOB_ID.fullmatch(job):
        raise ValueError("Invalid job ID")
    parent = root / "jobs"
    path = parent / job
    if path.resolve() != path:
        raise ValueError("Job directories must be inside the lab runtime and not symlinked")
    return path


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    for command in ("check", "tick", "status"):
        sub.add_parser(command)
    auth = sub.add_parser("authorize")
    auth.add_argument("--client", type=Path, required=True)
    auth.add_argument("--port", type=int, default=8766)
    stage = sub.add_parser("queue")
    stage.add_argument("job")
    stage.add_argument("--facebook-draft", action="store_true")
    release = sub.add_parser("schedule")
    release.add_argument("job")
    release.add_argument("--release-sha", required=True)
    release.add_argument("--at", required=True)
    release.add_argument("--facebook", action="store_true")
    release.add_argument("--facebook-native", action="store_true")
    thumb = sub.add_parser("thumbnail")
    thumb.add_argument("job")
    thumb.add_argument("--filename", default="cover.jpg")
    thumb.add_argument("--seconds", type=float)
    thumb.add_argument("--headline")
    cancel = sub.add_parser("unschedule")
    cancel.add_argument("job")
    dashboard = sub.add_parser("dashboard")
    dashboard.add_argument("--port", type=int, default=8796)
    watch = sub.add_parser("watch")
    watch.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    if socket.gethostname().split(".")[0] != "busbar":
        parser.error("This workflow runs only on busbar")
    os.umask(0o077)
    root = ROOT.resolve()
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    if args.action == "dashboard":
        serve(root, args.port)
        return
    if args.action == "status":
        print(json.dumps(snapshot(root), ensure_ascii=False, indent=2))
        return
    cfg = config(root)
    if args.action == "watch" and args.interval < 60:
        parser.error("Use a check interval of at least 60 seconds")
    while True:
        with (root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == "authorize":
                authorize(root, cfg, args.client, args.port)
            elif args.action == "queue":
                print(json.dumps(queue(job_dir(root, args.job), cfg, facebook_draft=args.facebook_draft), ensure_ascii=False))
            elif args.action == "schedule":
                schedule(
                    job_dir(root, args.job), args.release_sha, args.at,
                    facebook=args.facebook or args.facebook_native, facebook_native=args.facebook_native,
                    now=datetime.now(timezone.utc),
                )
            elif args.action == "thumbnail":
                directory = job_dir(root, args.job)
                if Path(args.filename).name != args.filename or Path(args.filename).suffix.lower() not in (".jpg", ".jpeg", ".png"):
                    parser.error("Use a JPEG or PNG filename inside the current job")
                if args.seconds is not None:
                    if not args.headline or Path(args.filename).suffix.lower() not in (".jpg", ".jpeg"):
                        parser.error("Generate a JPEG with a short Sinhala headline")
                    media, _ = verify_inputs(directory, read(directory / "state.json"))
                    make_cover(media, directory / args.filename, args.seconds, args.headline)
                bind_thumbnail(directory, args.filename)
            elif args.action == "unschedule":
                path = job_dir(root, args.job) / "state.json"
                row = read(path)
                if row["state"] not in ("scheduled", "native_scheduled"):
                    raise ValueError("Only a job before any public operation can be unscheduled")
                row.pop("release")
                row.update(state="private_verified", detail="Schedule withdrawn; the upload remains private")
                save(path, row)
            else:
                print(json.dumps(tick(root, cfg, run_jobs=args.action != "check"), ensure_ascii=False), flush=True)
        if args.action != "watch":
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"sinhala-channel-lab: {safe_error(exc)}", file=sys.stderr)
        sys.exit(1)
