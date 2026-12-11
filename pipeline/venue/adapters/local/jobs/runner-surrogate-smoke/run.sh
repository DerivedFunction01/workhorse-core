#!/bin/bash
# Surrogate bridge smoke: fetch the declared credential's
# surrogate over the bridged auth-daemon socket and call the
# credential's registered host with it, using only the
# launch environment the bridge stamps. The credential's
# registered name and probe target are the deployment's
# registration, resolved by the dispatch from its
# untracked config and staged into this run dir as
# surrogate-registration.json — no provider name or host
# stands in this job. The socket environment variable's
# name is likewise registration data: the staged
# registration carries the broker profile's
# socket_env_var, and this job reads the socket path
# through that name, never a hardcoded variable.
set -u
sock_var=$(python3 -c 'import json; print(json.load(open("surrogate-registration.json")).get("socket_env_var") or "")')
sock_path=""
if [ -n "$sock_var" ]; then
  sock_path="${!sock_var:-}"
fi
{
  echo "socket-env-var: ${sock_var:-UNSET}"
  echo "socket-path: ${sock_path:-UNSET}"
  echo "socket-stands: $([ -S "${sock_path:-/none}" ] && echo yes || echo no)"
  echo "ca-stands: $([ -f "${SSL_CERT_FILE:-/none}" ] && echo yes || echo no)"
  echo "proxy-form: $(echo "${HTTPS_PROXY:-UNSET}" | sed 's|://[^@]*@|://<userinfo>@|')"
} > smoke-result.txt
python3 - >> smoke-result.txt 2>&1 <<'PYEOF'
import json, os, socket, urllib.request, urllib.error
from http.client import HTTPResponse
registration = json.load(open("surrogate-registration.json"))
body = json.dumps({"name": registration["name"]}).encode()
req = (b"POST /v1/credentials/surrogate HTTP/1.1\r\nHost: localhost\r\n"
       b"Content-Type: application/json\r\nContent-Length: "
       + str(len(body)).encode() + b"\r\n\r\n" + body)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(10)
s.connect(os.environ[registration["socket_env_var"]]); s.sendall(req)
resp = HTTPResponse(s); resp.begin()
payload = json.loads(resp.read().decode())
surr = next(e["surrogate"] for e in payload["credentials"] if str(e.get("surrogate", "")).startswith("hsurr:"))
print("surrogate-form: hsurr len", len(surr))
r = urllib.request.Request(registration["probe_url"])
r.add_header("Authorization", "Bearer " + surr)
try:
    with urllib.request.urlopen(r, timeout=25) as rsp:
        print("provider status:", rsp.status)
except urllib.error.HTTPError as e:
    print("provider HTTPError:", e.code)
PYEOF
echo "SMOKE DONE" >> smoke-result.txt
