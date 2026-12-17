"""Small, read-and-update-only Business Central client for the local screening POC."""

from dataclasses import dataclass
from http.client import HTTPException
import json
import os
import re
import time
from urllib import error, parse, request
from uuid import UUID


DEFAULT_API_BASE = "https://api.businesscentral.dynamics.com/v2.0"
DEFAULT_TOKEN_BASE = "https://login.microsoftonline.com"
TIMEOUT_SECONDS = 60
MAX_RESPONSE_BYTES = 1024 * 1024
FIELD_ENV_NAMES = {
    "application_no": "BC_FIELD_APP_NO",
    "status": "BC_FIELD_STATUS",
    "mode": "BC_FIELD_MODE",
    "session_id": "BC_FIELD_SESSION_ID",
    "summary": "BC_FIELD_SUMMARY",
}
# Optional mappings: when unset, that data stays local and is never sent.
OPTIONAL_FIELD_ENV_NAMES = {
    "transcript": "BC_FIELD_TRANSCRIPT",
    "sync_message": "BC_FIELD_SYNC_MESSAGE",
}
SYNC_MESSAGE_LIMIT = 250  # Matches the Text[250] sync message field in the BC extension.
_GUID = re.compile(r"\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?")
_URL = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://\S+")
_BEARER = re.compile(r"(?i)\bbearer\s+\S+")


def safe_sync_message(text, secrets=()):
    """One-line, redacted text of at most SYNC_MESSAGE_LIMIT characters for the BC sync message field.

    Defence in depth: callers already pass redacted messages, but secrets, bearer tokens, URLs and GUIDs
    (tenant, company or client IDs) are masked again, and control characters and stack-trace lines are
    collapsed to spaces."""
    text = " ".join(str(text or "").split())
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    text = _BEARER.sub("Bearer <redacted>", text)
    text = _URL.sub("<url>", text)
    text = _GUID.sub("<id>", text)
    if len(text) > SYNC_MESSAGE_LIMIT:
        text = text[:SYNC_MESSAGE_LIMIT - 3].rstrip() + "..."
    return text


class BCError(Exception):
    """A safe-to-display Business Central integration error."""


class NoRedirect(request.HTTPRedirectHandler):
    """Prevent credentials from being forwarded to redirected hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class BCConfig:
    tenant_id: str
    client_id: str
    client_secret: str
    environment: str
    company_id: str
    api_route: str
    fields: dict
    api_base: str = DEFAULT_API_BASE
    token_base: str = DEFAULT_TOKEN_BASE

    @classmethod
    def from_env(cls, environ=None):
        values = os.environ if environ is None else environ
        required = {
            "BC_TENANT_ID": values.get("BC_TENANT_ID", "").strip(),
            "BC_CLIENT_ID": values.get("BC_CLIENT_ID", "").strip(),
            "BC_CLIENT_SECRET": values.get("BC_CLIENT_SECRET", ""),
            "BC_ENVIRONMENT": values.get("BC_ENVIRONMENT", "").strip(),
            "BC_COMPANY_ID": values.get("BC_COMPANY_ID", "").strip(),
            "BC_API_ROUTE": values.get("BC_API_ROUTE", "").strip(),
        }
        missing = [name for name, value in required.items() if not value]
        missing.extend(name for name in FIELD_ENV_NAMES.values() if not values.get(name, "").strip())
        if missing:
            raise BCError("Set the required Business Central environment variables: " + ", ".join(missing) + ".")

        if any(c in required["BC_CLIENT_SECRET"] for c in "\r\n"):
            raise BCError("BC_CLIENT_SECRET must be a single line.")
        for name in ("BC_TENANT_ID", "BC_CLIENT_ID", "BC_ENVIRONMENT"):
            if any(c in required[name] for c in "\r\n"):
                raise BCError(f"{name} must be a single line.")
        try:
            company_id = str(UUID(required["BC_COMPANY_ID"]))
        except (ValueError, AttributeError, TypeError) as exc:
            raise BCError("BC_COMPANY_ID must be a GUID.") from exc

        route = required["BC_API_ROUTE"]
        if (route.startswith(("/", "\\")) or "\\" in route or "?" in route or "#" in route
                or route.count("{company_id}") != 1 or any(part in {"", ".", ".."}
                                                            for part in route.split("/"))):
            raise BCError("BC_API_ROUTE must be a relative API collection path with one {company_id} placeholder.")
        if not re.fullmatch(r"[A-Za-z0-9._~{}()/=-]+", route):
            raise BCError("BC_API_ROUTE contains unsupported characters.")

        fields = {key: values.get(env_name, "").strip() for key, env_name in FIELD_ENV_NAMES.items()}
        fields.update({key: values.get(env_name, "").strip() for key, env_name in OPTIONAL_FIELD_ENV_NAMES.items()
                       if values.get(env_name, "").strip()})
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) for value in fields.values()):
            raise BCError("Business Central field environment variables must contain JSON property names only.")

        api_base = values.get("BC_API_BASE", DEFAULT_API_BASE).strip().rstrip("/")
        _validate_url(api_base, "BC_API_BASE")
        token_base = values.get("BC_TOKEN_BASE", DEFAULT_TOKEN_BASE).strip().rstrip("/")
        _validate_url(token_base, "BC_TOKEN_BASE")
        return cls(
            tenant_id=required["BC_TENANT_ID"],
            client_id=required["BC_CLIENT_ID"],
            client_secret=required["BC_CLIENT_SECRET"],
            environment=required["BC_ENVIRONMENT"],
            company_id=company_id,
            api_route=route,
            fields=fields,
            api_base=api_base,
            token_base=token_base,
        )


@dataclass(frozen=True)
class BCRecord:
    entity_url: str
    etag: str
    entity: dict


def _validate_url(value, variable_name):
    parsed = parse.urlsplit(value)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not parsed.hostname or parsed.scheme not in {"https", "http"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise BCError(f"{variable_name} must be an HTTPS URL without credentials, query or fragment.")
    if parsed.scheme != "https" and not local:
        raise BCError(f"Use HTTPS for remote {variable_name}; HTTP is allowed only for localhost tests.")


def _etag(entity, headers):
    return entity.get("@odata.etag") or headers.get("ETag") or headers.get("Etag")


def _contains_path_traversal(path):
    for segment in path.split("/"):
        decoded = segment
        for _ in range(8):
            next_decoded = parse.unquote(decoded)
            if next_decoded == decoded:
                break
            decoded = next_decoded
        else:
            return True
        if "\\" in decoded or any(part in {".", ".."} for part in decoded.split("/")):
            return True
    return False


def _normalize_odata_path(path):
    unreserved = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"

    def normalize_escape(match):
        escaped = chr(int(match.group(1), 16))
        if escaped in unreserved or escaped in "()":
            return escaped
        return "%" + match.group(1).upper()

    normalized = re.sub(r"%([0-9A-Fa-f]{2})", normalize_escape, path)
    company_guid = r"(?i)(/companies\()([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(\))"
    return re.sub(company_guid, lambda match: match.group(1) + match.group(2).lower() + match.group(3), normalized)


def _is_record_path_in_collection(path, collection_path):
    normalized_path = _normalize_odata_path(path)
    normalized_collection = _normalize_odata_path(collection_path)
    return normalized_path.startswith(normalized_collection + "(")


def _origin_key(parsed):
    try:
        port = parsed.port
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    host = parsed.hostname
    if not scheme or not host:
        return None
    if port is None:
        port = {"http": 80, "https": 443}.get(scheme)
    return scheme, host.lower(), port


def _resolve_odata_link(link, service_base, api_base):
    try:
        parsed = parse.urlsplit(link)
    except ValueError:
        return None
    if parsed.query or parsed.fragment or "\\" in parsed.path or _contains_path_traversal(parsed.path):
        return None
    if parsed.scheme or link.startswith("//"):
        return link
    if link.startswith("/"):
        return parse.urljoin(api_base + "/", link)
    return parse.urljoin(service_base, link)


class BCClient:
    """Use Entra client credentials and a configured, versioned BC API collection."""

    def __init__(self, config, opener=None, token_url=None):
        self.config = config
        self.opener = opener or request.build_opener(NoRedirect())
        self.token_url = token_url or (
            f"{config.token_base}/{parse.quote(config.tenant_id, safe='')}/oauth2/v2.0/token"
        )
        _validate_url(self.token_url, "Entra token endpoint")
        self._access_token = None
        self._token_expires_at = 0.0

    @classmethod
    def from_env(cls, environ=None):
        return cls(BCConfig.from_env(environ))

    @property
    def transcript_enabled(self):
        """True when BC_FIELD_TRANSCRIPT maps a transcript stream; otherwise the transcript stays local."""
        return "transcript" in self.config.fields

    def _read_request(self, method, url, data=None, headers=None):
        request_headers = dict(headers or {})
        req = request.Request(url, data=data, headers=request_headers, method=method)
        try:
            with self.opener.open(req, timeout=TIMEOUT_SECONDS) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                response_headers = response.headers
        except error.HTTPError as exc:
            code = exc.code
            exc.close()
            if 300 <= code < 400:
                raise BCError("Business Central request was redirected; refusing to forward credentials.") from exc
            hint = {
                400: "Check the configured API route and field mapping.",
                401: "Check the Entra application credentials and consent.",
                403: "Check Business Central application and company permissions.",
                404: "Check the environment, company and published API route.",
                409: "The record changed during sync; rerun after reviewing the current record.",
                412: "The record changed during sync; refresh and retry manually.",
                429: "Business Central throttled the request; try again later.",
            }.get(code, "Check Business Central availability and integration configuration.")
            raise BCError(f"Business Central request failed (HTTP {code}). {hint}") from exc
        except TimeoutError as exc:
            raise BCError("Business Central request timed out after 60 seconds.") from exc
        except (error.URLError, OSError, HTTPException) as exc:
            raise BCError("Could not reach Business Central. Check network and TLS configuration.") from exc
        if len(body) > MAX_RESPONSE_BYTES:
            raise BCError("Business Central response exceeded the 1 MB limit.")
        return body, response_headers

    def _get_access_token(self):
        now = time.monotonic()
        if self._access_token and now < self._token_expires_at:
            return self._access_token
        form = parse.urlencode({
            "client_id": self.config.client_id,
            "client_secret": self.config.client_secret,
            "scope": "https://api.businesscentral.dynamics.com/.default",
            "grant_type": "client_credentials",
        }).encode("utf-8")
        body, _ = self._read_request(
            "POST", self.token_url, form,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        try:
            result = json.loads(body)
            token = result["access_token"]
            expires_in = int(result.get("expires_in", 3600))
            if not isinstance(token, str) or not token or expires_in <= 0:
                raise ValueError("invalid token response")
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise BCError("Entra returned an invalid token response; response details were suppressed.") from exc
        self._access_token = token
        self._token_expires_at = now + max(0, expires_in - 60)
        return token

    def _api_request(self, method, url, data=None, extra_headers=None):
        headers = {
            "Authorization": "Bearer " + self._get_access_token(),
            "Accept": "application/json;odata.metadata=full",
        }
        headers.update(extra_headers or {})
        body, response_headers = self._read_request(method, url, data, headers)
        if not body:
            return {}, response_headers
        try:
            result = json.loads(body)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise BCError("Business Central returned an invalid JSON response; response details were suppressed.") from exc
        if not isinstance(result, dict):
            raise BCError("Business Central returned an unexpected response; response details were suppressed.")
        return result, response_headers

    @property
    def collection_url(self):
        route = self.config.api_route.replace(
            "{company_id}", parse.quote(self.config.company_id, safe="")
        )
        return "/".join((
            self.config.api_base,
            parse.quote(self.config.tenant_id, safe=""),
            parse.quote(self.config.environment, safe=""),
            route,
        ))

    def _entity_url(self, application_no):
        escaped = application_no.replace("'", "''")
        field = self.config.fields["application_no"]
        key = f"{field}='{escaped}'"
        return self.collection_url + "(" + parse.quote(key, safe="='()") + ")"

    @property
    def service_url(self):
        """OData service root (the folder of $metadata): the route before its companies({company_id}) segment.

        BC returns relative edit links such as companies(<id>)/<entitySet>('<key>') against this root.
        """
        segments = self.config.api_route.split("/")
        index = next(i for i, part in enumerate(segments) if "{company_id}" in part)
        root = "/".join(segments[:index])
        return "/".join(part for part in (
            self.config.api_base,
            parse.quote(self.config.tenant_id, safe=""),
            parse.quote(self.config.environment, safe=""),
            root,
        ) if part) + "/"

    def _collection_link(self, link, fallback):
        if not isinstance(link, str) or not link:
            return fallback
        edit_url = _resolve_odata_link(link, self.service_url, self.config.api_base)
        if edit_url is None:
            raise BCError("Business Central returned an unsafe record edit link; update was skipped.")
        return edit_url

    def get_application(self, application_no):
        if not isinstance(application_no, str) or not application_no.strip():
            raise BCError("The Business Central application number must not be empty.")
        if any(char in application_no for char in "\r\n\x00"):
            raise BCError("The Business Central application number contains unsupported characters.")
        field = self.config.fields["application_no"]
        params = parse.urlencode({"$filter": f"{field} eq '{application_no.replace(chr(39), chr(39) * 2)}'", "$top": "2"})
        url = self.collection_url + "?" + params
        result, headers = self._api_request("GET", url)
        records = result.get("value")
        if not isinstance(records, list):
            raise BCError("Business Central lookup returned an unexpected result shape.")
        if not records:
            raise BCError("No matching Business Central application was found.")
        if len(records) != 1 or not isinstance(records[0], dict):
            raise BCError("Business Central application lookup was not unique.")
        entity = records[0]
        returned_key = entity.get(field)
        if returned_key is not None and str(returned_key) != application_no:
            raise BCError("Business Central returned a record that did not match the requested application.")
        etag = _etag(entity, headers)
        if not isinstance(etag, str) or not etag:
            raise BCError("Business Central did not return an ETag; refusing to update the record.")
        fallback_url = self._entity_url(application_no)
        entity_url = self._collection_link(entity.get("@odata.editLink"), fallback_url)
        api_origin = parse.urlsplit(self.config.api_base)
        edit_origin = parse.urlsplit(entity_url)
        collection_path = parse.urlsplit(self.collection_url).path
        if (edit_origin.username or edit_origin.password
                or _origin_key(edit_origin) != _origin_key(api_origin)
                or edit_origin.query or edit_origin.fragment
                or _contains_path_traversal(edit_origin.path)
                or not _is_record_path_in_collection(edit_origin.path, collection_path)):
            raise BCError("Business Central returned an unexpected record edit link; update was skipped.")
        return BCRecord(entity_url, etag, entity)

    def completed_by_other_session(self, record, session_id):
        """Rerun guard: True when the record already shows Completed for a different (or unknown) session.

        A Completed record written by this same session (for example during --bc-resync) is not blocked."""
        fields = self.config.fields
        if record.entity.get(fields["status"]) != "Completed":
            return False
        stored = str(record.entity.get(fields["session_id"]) or "").strip().strip("{}").lower()
        return stored != str(session_id).strip().strip("{}").lower()

    @property
    def sync_message_enabled(self):
        """True when BC_FIELD_SYNC_MESSAGE maps the sync message field; otherwise no message is sent."""
        return "sync_message" in self.config.fields

    def patch_metadata(self, record, status, mode, session_id, sync_message=None):
        """Conditional metadata PATCH. sync_message ("" clears it) is sent only when the field is mapped."""
        fields = self.config.fields
        payload = {
            fields["status"]: status,
            fields["mode"]: mode,
            fields["session_id"]: str(session_id),
        }
        if self.sync_message_enabled and sync_message is not None:
            payload[fields["sync_message"]] = safe_sync_message(sync_message, (self.config.client_secret,))
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._api_request("PATCH", record.entity_url, data, {
            "Content-Type": "application/json; charset=utf-8",
            "If-Match": record.etag,
        })

    def put_summary(self, record, summary_bytes):
        self._put_stream(record, "summary", summary_bytes)

    def put_transcript(self, record, transcript_bytes):
        if not self.transcript_enabled:
            raise BCError("Transcript upload is not configured (BC_FIELD_TRANSCRIPT is unset); upload was skipped.")
        self._put_stream(record, "transcript", transcript_bytes)

    def _put_stream(self, record, field_key, content):
        field = self.config.fields[field_key]
        label = field_key + " stream"
        link = record.entity.get(field + "@odata.mediaEditLink")
        if not isinstance(link, str) or not link:
            raise BCError(f"Business Central metadata did not expose a {label} edit link; upload was skipped.")
        edit_url = _resolve_odata_link(link, self.service_url, self.config.api_base)
        if edit_url is None:
            raise BCError(f"Business Central returned an unsafe {label} link; upload was skipped.")
        api_origin = parse.urlsplit(self.config.api_base)
        edit_origin = parse.urlsplit(edit_url)
        if (edit_origin.username or edit_origin.password
                or _origin_key(edit_origin) != _origin_key(api_origin)):
            raise BCError(f"Business Central {label} link has an unexpected host; upload was skipped.")
        collection_path = parse.urlsplit(self.collection_url).path
        if (edit_origin.query or edit_origin.fragment
                or _contains_path_traversal(edit_origin.path)
                or not _is_record_path_in_collection(edit_origin.path, collection_path)):
            raise BCError(f"Business Central {label} link is outside the configured collection; upload was skipped.")
        # BC API pages publish no media ETag for BLOB streams; the stream belongs to the record, so the
        # record ETag from the lookup just before this upload keeps the write conditional.
        media_etag = record.entity.get(field + "@odata.mediaEtag")
        if not isinstance(media_etag, str) or not media_etag:
            media_etag = record.etag
        # BC documents PATCH (not PUT) for writing Edm.Stream properties on API pages.
        self._read_request("PATCH", edit_url, content, {
            "Authorization": "Bearer " + self._get_access_token(),
            "Accept": "application/json",
            "Content-Type": "application/octet-stream",
            "If-Match": media_etag,
        })
