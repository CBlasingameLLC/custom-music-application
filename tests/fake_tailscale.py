"""A stand-in for the `tailscale` command, for the tests of the Jam: it says what Tailscale's documentation says the command says, and what each way of going wrong is said to look like.

What it does is set by the file named in FAKE_TAILSCALE_STATE (JSON; the test writes it and reads it back), and every command it is given is added to the file named in FAKE_TAILSCALE_LOG.

    backend      the BackendState that `status --json` gives ("Running")           dns       the name of the computer ("musicpi.tail1234.ts.net.")
    certs        the CertDomains list, or null for none                            capmap    the Self.CapMap, or null for none (and `capabilities`, the older list)
    status_fails  `status --json` exits with 1                                      mode      what `funnel ... <address>` does: ok, not_enabled, denied, no_https, fail, hang, and what Tailscale's source says it says: https_off, no_funnel_attribute, port_not_allowed, shields_up, taken, busy, operator_real
    off           what `funnel ... off` does: ok, fail, denied (not the operator), or needs_full (it only takes the command with the address and the flags), needs_short (only the command without the address)
    on            the Funnel ports that are on, kept up to date by the commands
"""

import json
import os
import sys
import time

APPROVE = "https://login.tailscale.com/f/funnel?node=nTESTNODE1CNTRL"

# What Tailscale's own source says (ipn/serve.go, ipn/ipnlocal/serve.go, cmd/tailscale/cli/serve_v2.go and cli.go) when it will not.
REAL = {
    "https_off": "Funnel not available; HTTPS must be enabled. See https://tailscale.com/s/https.",
    "no_funnel_attribute": 'Funnel not available; "funnel" node attribute not set. See https://tailscale.com/s/no-funnel.',
    "port_not_allowed": "port {port} is not allowed for funnel; allowed ports are: [443 10000]",
    "shields_up": "Unable to turn on Funnel while shields-up is enabled",
    "taken": "listener already exists for port {port}",
    "busy": "Another client is changing the serve config; please try again.",
    "operator_real": "Access denied: serve config denied\n\nUse 'sudo tailscale funnel --bg --https={port} http://127.0.0.1:8765'.\nTo not require root, use 'sudo tailscale set --operator=$USER' once.",
}


def main(argv: list[str]) -> int:
    path = os.environ["FAKE_TAILSCALE_STATE"]
    with open(path, encoding="utf-8") as handle:
        state = json.load(handle)
    with open(os.environ["FAKE_TAILSCALE_LOG"], "a", encoding="utf-8") as log:
        log.write(" ".join(argv) + "\n")
    if argv[:2] == ["status", "--json"]:
        if state.get("status_fails"):
            print("failed to connect to local tailscaled; it doesn't appear to be running", file=sys.stderr)
            return 1
        me = {"DNSName": state.get("dns", "musicpi.tail1234.ts.net.")}
        if state.get("capmap") is not None:
            me["CapMap"] = state["capmap"]
        if state.get("capabilities") is not None:
            me["Capabilities"] = state["capabilities"]
        out = {"BackendState": state.get("backend", "Running"), "Self": me}
        if state.get("certs") is not None:
            out["CertDomains"] = state["certs"]
        print(json.dumps(out))
        return 0
    if argv[:1] == ["funnel"]:
        port = next((int(a.split("=", 1)[1]) for a in argv if a.startswith("--https=")), 443)
        if argv[-1] == "off":
            has_address = any(a.startswith("http://") for a in argv)
            mode = state.get("off", "ok")
            if mode == "denied":
                print("Access denied: serve config denied", file=sys.stderr)
                return 1
            if mode == "fail" or (mode == "needs_full" and not (has_address and "--bg" in argv)) or (mode == "needs_short" and has_address):
                print("error: invalid arguments", file=sys.stderr)
                return 1
            state["on"] = [p for p in state.get("on", []) if p != port]
            _save(path, state)
            return 0
        mode = state.get("mode", "ok")
        if mode in ("not_enabled", "hang"):
            print(f"\nFunnel is not enabled on your tailnet.\nTo enable, visit:\n\n         {APPROVE}\n", flush=True)
            if mode == "hang":
                time.sleep(60)
            return 1
        if mode == "denied":
            print("Access denied: serve config denied", file=sys.stderr)
            return 1
        said = REAL.get(mode)
        if said:
            print(said.replace("{port}", str(port)), file=sys.stderr)
            return 1
        if mode == "no_https":
            print("HTTPS is not enabled for your tailnet; certificates cannot be provisioned", file=sys.stderr)
            return 1
        if mode == "fail":
            print("something went wrong", file=sys.stderr)
            return 1
        state["on"] = sorted({*state.get("on", []), port})
        _save(path, state)
        print(f"Available on the internet:\n\nhttps://{state.get('dns', 'musicpi.tail1234.ts.net.').rstrip('.')}:{port}/\n|-- / proxy http://127.0.0.1\n")
        return 0
    print(f"unknown command: {argv}", file=sys.stderr)
    return 2


def _save(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
