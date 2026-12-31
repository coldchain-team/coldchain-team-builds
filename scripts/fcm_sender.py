#!/usr/bin/env python3
"""Sends one push per unread trip assignment, then marks the record sent.

Runs from GitHub Actions every 5 minutes. Reads /rooms/main/notifs and
/rooms/main/tokens with the same anonymous Firebase auth the app uses, and
sends through FCM HTTP v1 with the service account in the FCM_KEY secret.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

DB = "https://coldchain-trips-default-rtdb.europe-west1.firebasedatabase.app/rooms/main"
WEBKEY = "AIzaSyBwDxZRrl1wVdGiqlSVthOnNXW8YmhIG3k"
CHANNEL = "trips"


def post_json(url, payload, headers=None):
    data = json.dumps(payload).encode()
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode()
    return json.loads(body) if body.strip() else None


def db(path, method="GET", payload=None):
    url = DB + path + ".json?auth=" + TOKEN
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode()
    return json.loads(body) if body.strip() else None


def access_token(sa):
    """Mint a Google access token for the FCM scope straight from the service account key."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(
        sa, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    creds.refresh(Request())
    return creds.token, sa["project_id"]


def main():
    raw = os.environ.get("FCM_KEY")
    if not raw:
        print("FCM_KEY secret is empty")
        return 0
    sa = json.loads(raw)
    token, project = access_token(sa)

    global TOKEN
    TOKEN = post_json(
        "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=" + WEBKEY,
        {"returnSecureToken": True},
    )["idToken"]

    notifs = db("/notifs") or {}
    tokens = db("/tokens") or {}
    pending = [k for k, v in notifs.items()
               if isinstance(v, dict) and v.get("to") and not v.get("sent")]
    print("pending: %d, token owners: %d" % (len(pending), len(tokens)))
    if not pending:
        return 0

    sent = 0
    for nid in pending:
        n = notifs[nid]
        mine = tokens.get(n["to"]) or {}
        targets = []
        for rec in mine.values():
            tok = rec.get("token") if isinstance(rec, dict) else rec
            if tok:
                targets.append((rec.get("id") if isinstance(rec, dict) else tok, tok))
        for tokid, tok in targets:
            msg = {
                "message": {
                    "token": tok,
                    "notification": {"title": "طلعة جديدة عليك", "body": n.get("msg", "")},
                    "android": {"priority": "high",
                                "notification": {"channel_id": CHANNEL, "sound": "default"}},
                    "data": {"tripId": str(n.get("tripId", "")), "notifId": nid},
                }
            }
            try:
                post_json("https://fcm.googleapis.com/v1/projects/%s/messages:send" % project,
                          msg, {"Authorization": "Bearer " + token})
                sent += 1
                print("sent %s to %s" % (nid, n["to"]))
            except urllib.error.HTTPError as e:
                body = e.read().decode()
                print("fcm %s: %s" % (e.code, body[:300]))
                if "UNREGISTERED" in body or "INVALID_ARGUMENT" in body and "token" in body:
                    db("/tokens/%s/%s" % (urllib.parse.quote(n["to"], safe=""), tokid), "DELETE")
        db("/notifs/%s/sent" % nid, "PUT", True)
    print("done, %d messages" % sent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
