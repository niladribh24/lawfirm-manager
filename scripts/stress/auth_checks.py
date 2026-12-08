"""Authentication edge cases against a running API.

no token, garbage token, tampered payload (signature kept), token signed with another key, alg=none,
expired token, wrong password, unknown user, lockout after LOGIN_MAX_FAILURES (per username, in memory
in ONE API process: a restart clears it), and that the lockout does not reveal whether a user exists.
The lockout is exercised on a throwaway username plus one real client login, so the demo logins used
elsewhere are not locked (a lock lasts LOGIN_LOCK_MINUTES).
"""
from __future__ import annotations

import base64
import json
import sys
import time

from jose import jwt

from common import USERS, Results, _env, client, hdr, token, wait_api


def b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=").decode()


def main() -> int:
    wait_api()
    r = Results("Auth")
    http = client()
    lawyer = next(u for u, x in USERS.items() if x["role"] == "lawyer")
    good = token(lawyer)
    h, p, sig = good.split(".")
    claims = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    secret = _env().get("JWT_SECRET")

    cases = {
        "no token": {},
        "garbage token": {"Authorization": "Bearer not.a.jwt"},
        "wrong scheme": {"Authorization": f"Basic {good}"},
        "tampered payload (role=admin, old signature)": {"Authorization": f"Bearer {h}.{b64({**claims, 'role': 'admin'})}.{sig}"},
        "signed with another key": {"Authorization": "Bearer " + jwt.encode({**claims, "role": "admin"}, "x" * 40, algorithm="HS256")},
        "alg=none": {"Authorization": f"Bearer {b64({'alg': 'none', 'typ': 'JWT'})}.{b64({**claims, 'role': 'admin'})}."},
        "expired": {"Authorization": "Bearer " + jwt.encode({**claims, "exp": int(time.time()) - 60}, secret, algorithm="HS256")},
        "no exp claim": {"Authorization": "Bearer " + jwt.encode({k: v for k, v in claims.items() if k != "exp"}, secret, algorithm="HS256")},
        "valid signature, forged role (lawyer->admin)": {"Authorization": "Bearer " + jwt.encode({**claims, "role": "admin"}, secret, algorithm="HS256")},
    }
    for name, headers in cases.items():
        resp = http.get("/cases", headers=headers)
        r.check(f"{name} -> 401", resp.status_code == 401, f"{resp.status_code} {resp.text[:150]}")
        r.check(f"{name}: no data in body", "items" not in resp.text)
    r.check("valid token -> 200 (control)", http.get("/cases", headers=hdr(lawyer)).status_code == 200)
    r.check("admin-only route with lawyer token -> 403", http.get("/audit", headers=hdr(lawyer)).status_code == 403)

    # wrong password / unknown user: same status and message
    real_client = [u for u, x in USERS.items() if x["role"] == "client"][-1]
    wrong = http.post("/auth/login", data={"username": real_client, "password": "definitely-wrong-1!"})
    unknown = http.post("/auth/login", data={"username": "no.such.user.zz", "password": "definitely-wrong-1!"})
    r.check("wrong password -> 401", wrong.status_code == 401, wrong.text[:150])
    r.check("unknown user -> 401 with the same message", unknown.status_code == 401 and unknown.json() == wrong.json(),
            f"{wrong.text[:100]} vs {unknown.text[:100]}")
    r.check("no password hash in error", "$2b$" not in wrong.text + unknown.text)
    for bad in ({"username": "", "password": ""}, {"username": "x" * 5000, "password": "y"},
                {"username": "admin' OR '1'='1", "password": "' OR '1'='1"}, {"username": "😀", "password": "😀"}):
        resp = http.post("/auth/login", data=bad)
        r.check(f"login with {repr(bad['username'][:20])} -> 401/422, not 500", resp.status_code in (401, 422), str(resp.status_code))

    # lockout: real user (4 more failures; 1 already above) and an unknown user behave the same
    for name in (real_client, "no.such.user.zz"):
        codes = [http.post("/auth/login", data={"username": name, "password": "bad-pass-123!"}).status_code
                 for _ in range(6)]
        r.check(f"lockout for {'real' if name == real_client else 'unknown'} user: 401s then 429",
                codes[-1] == 429 and 401 in codes, str(codes))
    locked = http.post("/auth/login", data={"username": real_client, "password": USERS[real_client]["password"]})
    r.check("correct password while locked -> still 429 (Retry-After set)",
            locked.status_code == 429 and "retry-after" in {k.lower() for k in locked.headers}, f"{locked.status_code}")
    other = http.post("/auth/login", data={"username": lawyer, "password": USERS[lawyer]["password"]})
    r.check("lock is per username: another user can still log in", other.status_code == 200)
    print(f"  note: {real_client} stays locked for LOGIN_LOCK_MINUTES in THIS API process only (restart clears it)")
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
