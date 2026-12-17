"""Read-only diagnostic: show the record/stream links Business Central returns, with tenant/company IDs masked.

Usage (same PowerShell window as the BC_* variables):
    python .\tools\bc_link_check.py <application-number>
Makes one token request and one GET. Never prints the token, secret or record field values.
"""

import re
import sys
from pathlib import Path
from urllib import parse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # project root, for bc_client
import bc_client  # noqa: E402
from bc_client import BCClient, BCError  # noqa: E402


def main():
    if len(sys.argv) != 2:
        print("Usage: python .\tools\bc_link_check.py <application-number>")
        return 2
    app_no = sys.argv[1]
    try:
        client = BCClient.from_env()
    except BCError as exc:
        print("Config error:", exc)
        return 1
    cfg = client.config
    secrets = [(cfg.tenant_id, "<tenant>"), (cfg.company_id, "<company>"), (cfg.environment, "<env>")]

    def mask(value):
        text = str(value)
        for raw, label in secrets:
            for variant in {raw, raw.upper(), raw.lower(), parse.quote(raw, safe="")}:
                text = re.sub(re.escape(variant), label, text, flags=re.IGNORECASE)
        return re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                      "<other-guid>", text)

    field = cfg.fields["application_no"]
    query = parse.urlencode({"$filter": f"{field} eq '{app_no.replace(chr(39), chr(39) * 2)}'", "$top": "2"})
    try:
        result, headers = client._api_request("GET", client.collection_url + "?" + query)
    except BCError as exc:
        print("Lookup failed:", exc)
        return 1

    print("configured collection:", mask(client.collection_url))
    print("client service root:  ", mask(client.service_url))
    print("@odata.context:       ", mask(result.get("@odata.context")))
    records = result.get("value") or []
    print("records found:        ", len(records))
    if not records:
        return 1
    entity = records[0]
    print("record key returned:  ", entity.get(field) == app_no)
    print("has @odata.etag:      ", bool(entity.get("@odata.etag")), "| ETag header:", bool(headers.get("ETag")))
    # Property names and JSON types only (never values), to copy the published shape into the fake server.
    shape = {key: type(value).__name__ for key, value in entity.items() if "@odata." not in key}
    print("properties (type only):", ", ".join(f"{key}:{kind}" for key, kind in sorted(shape.items())))
    for key in sorted(entity):
        if key.startswith("@odata.") or "@odata." in key:
            if key.endswith(("etag", "Etag")):
                print(f"{key}: <present>")
            else:
                print(f"{key}: {mask(entity[key])}")

    link = entity.get("@odata.editLink")
    if link:
        resolved = bc_client._resolve_odata_link(link, client.service_url, cfg.api_base)
        print("\nedit link resolved by client:", mask(resolved))
        if resolved:
            path = parse.urlsplit(resolved).path
            collection_path = parse.urlsplit(client.collection_url).path
            print("same origin:          ",
                  bc_client._origin_key(parse.urlsplit(resolved)) == bc_client._origin_key(parse.urlsplit(cfg.api_base)))
            print("inside collection:    ", bc_client._is_record_path_in_collection(path, collection_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
