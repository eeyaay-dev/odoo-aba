import json
import logging

import requests

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

API_BASE = "https://api-v2.fattureincloud.it"
TIMEOUT = 30


class FicApi(models.AbstractModel):
    """Thin client for the Fatture in Cloud API v2.

    Token and company id live in ir.config_parameter (set by an administrator
    directly in the database, never in the repository):
      aba_fic.access_token, aba_fic.company_id
    Optional: aba_fic.numeration = own FIC numbering series for Odoo invoices (e.g. "/O/{year}", {year} = invoice year).
    Safety switches (all off unless set to "1"):
      aba_fic.allow_send   create documents in FIC
      aba_fic.sdi_dry_run  defaults to dry run; set to "0" for real SdI sending
    Rate limits (private app, per company): 300 requests / 5 min,
    1,000 / hour, 40,000 / month. Keep calls few.
    """
    _name = "aba.fic.api"
    _description = "Fatture in Cloud API client"

    # --- configuration ------------------------------------------------------
    @api.model
    def _icp(self):
        return self.env["ir.config_parameter"].sudo()

    @api.model
    def _token(self):
        token = self._icp().get_param("aba_fic.access_token")
        if not token:
            raise UserError(_("The Fatture in Cloud token is not set (system parameter aba_fic.access_token)."))
        return token

    @api.model
    def _company(self):
        company = self._icp().get_param("aba_fic.company_id")
        if not company:
            raise UserError(_("The Fatture in Cloud company id is not set. Use Accounting > Configuration > Fatture in Cloud > Fetch company."))
        return company

    # --- low level ----------------------------------------------------------
    @api.model
    def _call(self, method, path, payload=None, params=None):
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": "application/json"}
        try:
            resp = requests.request(method, f"{API_BASE}{path}", json=payload, params=params,
                                    headers=headers, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise UserError(_("Cannot reach Fatture in Cloud: %s", exc)) from exc
        if resp.status_code >= 400:
            # Never log the token; log status and FIC's error body only.
            _logger.warning("FIC %s %s -> %s %s", method, path, resp.status_code, resp.text[:500])
            raise UserError(_("Fatture in Cloud error %(code)s: %(body)s",
                              code=resp.status_code, body=resp.text[:500]))
        return resp.json()

    @api.model
    def _request(self, method, path, payload=None, params=None):
        return self._call(method, f"/c/{self._company()}{path}", payload=payload, params=params)

    # --- connection ---------------------------------------------------------
    @api.model
    def fetch_companies(self):
        """GET /user/companies -> list of {id, name, ...}."""
        data = self._call("GET", "/user/companies")
        return (data.get("data") or {}).get("companies", [])

    # --- read-only calls (safe) -------------------------------------------
    @api.model
    def list_received_documents(self, page=1, per_page=50):
        return self._request("GET", "/received_documents",
                             params={"type": "expense", "page": page, "per_page": per_page,
                                     "fieldset": "detailed", "sort": "-date"})

    @api.model
    def get_issued_document(self, document_id):
        return self._request("GET", f"/issued_documents/{int(document_id)}")

    # Odoo exemption code -> keywords found in the description of FIC's VAT type.
    # FIC's list has no machine-readable nature code, so we match on the description.
    # Override or extend with the system parameter aba_fic.vat_map, a JSON object such as {"N2.1": 44}.
    NATURE_KEYWORDS = {
        "N1": ["escluso art.15"],
        "N2.1": ["fuori campo iva art.7 ter"],
        "N2.2": ["non soggetta iva"],
        "N3.1": ["non imp. art.8 dpr", "non imp. art.8"],
        "N3.2": ["art.41 d.l. 427/93"],
        "N3.3": ["(rsm)"],
        "N4": ["esente art.10 dpr"],
        "N5": ["regime del margine"],
        "N6.1": ["art. 74/7-8"],
        "N6.2": ["art. 17/5"],
        "N6.3": ["settore edile subappalto"],
        "N6.4": ["17/6/a-bis"],
        "N6.5": ["telefoni cellulari"],
        "N6.6": ["prodotti elettronici"],
        "N6.7": ["17/6/a-ter"],
        "N6.8": ["gas/energia elettrica"],
    }

    @api.model
    def fic_vat_id(self, value, nature=None):
        """Return (id, matched) for a rate and, for 0% rates, the legal nature (N1, N2.1, ...).

        matched is False when a nature was asked for but no FIC type could be matched
        (the plain rate is returned instead and the caller should warn).
        """
        try:
            data = self._request("GET", "/info/vat_types").get("data") or []
        except UserError as exc:
            _logger.warning("FIC VAT type lookup failed: %s", exc)
            return None, False
        rate = [v for v in data if abs(float(v.get("value") or 0.0) - float(value)) < 0.001 and not v.get("is_disabled")]
        if nature:
            try:
                override = json.loads(self._icp().get_param("aba_fic.vat_map") or "{}")
            except ValueError:
                override = {}
            wanted = override.get(nature)
            if wanted is not None:
                for vat in rate:
                    if vat.get("id") == wanted:
                        return wanted, True
            for keyword in self.NATURE_KEYWORDS.get(nature, []):
                for vat in rate:
                    if keyword in (vat.get("description") or "").lower():
                        return vat.get("id"), True
        plain = [v for v in rate if not (v.get("description") or "").strip()]
        chosen = (plain or rate or [None])[0]
        return (chosen.get("id") if chosen else None), not nature

    @api.model
    def fic_vat_types(self):
        """Compact list of FIC's VAT types (id, value, description, ei_type) for checks and mapping."""
        data = self._request("GET", "/info/vat_types").get("data") or []
        return [{"id": v.get("id"), "value": v.get("value"), "description": v.get("description"),
                 "ei_type": v.get("ei_type"), "e_invoice": v.get("e_invoice"), "disabled": v.get("is_disabled")}
                for v in data]

    @api.model
    def fic_payment_accounts(self):
        """FIC balance accounts (id, name, type) from GET /settings/payment_accounts."""
        data = self._request("GET", "/settings/payment_accounts").get("data") or []
        return [{"id": a.get("id"), "name": a.get("name"), "type": a.get("type")} for a in data]

    @api.model
    def fic_default_payment_account(self, journal_code=None):
        """FIC balance account for a payment.

        Order: aba_fic.account_map (JSON {"<Odoo journal code>": <FIC account id>}) for the journal that
        received the money, then aba_fic.payment_account_id, then the first FIC account.
        """
        icp = self._icp()
        if journal_code:
            try:
                mapped = json.loads(icp.get_param("aba_fic.account_map") or "{}").get(journal_code)
            except ValueError:
                mapped = None
            if mapped:
                return int(mapped)
        configured = icp.get_param("aba_fic.payment_account_id")
        if configured:
            return int(configured)
        accounts = self.fic_payment_accounts()
        if not accounts:
            raise UserError(_("Fatture in Cloud has no balance account to book payments on."))
        return accounts[0]["id"]

    @api.model
    def find_client_id(self, vat):
        """Id of the FIC client with this VAT number (tries with and without the country prefix), or None."""
        v = (vat or "").replace(" ", "")
        if not v:
            return None
        candidates = [v]
        candidates.append(v[2:] if v[:2].isalpha() else "IT" + v)
        for candidate in candidates:
            try:
                data = self._request("GET", "/entities/clients",
                                     params={"q": f"vat_number = '{candidate}'", "fields": "id,name,vat_number"}).get("data") or []
            except UserError as exc:
                _logger.warning("FIC client lookup failed: %s", exc)
                return None
            if data:
                return data[0].get("id")
        return None

    @api.model
    def create_client(self, entity):
        """Create a client in FIC (guarded) and return its id."""
        self._check_send_allowed()
        data = self._request("POST", "/entities/clients", payload={"data": entity}).get("data") or {}
        return data.get("id")

    # --- write calls (guarded) --------------------------------------------
    @api.model
    def _check_send_allowed(self):
        if self._icp().get_param("aba_fic.allow_send") != "1":
            raise UserError(_("Sending to Fatture in Cloud is disabled (system parameter aba_fic.allow_send is not 1)."))

    @api.model
    def create_issued_document(self, data):
        self._check_send_allowed()
        return self._request("POST", "/issued_documents", payload={"data": data})

    @api.model
    def update_issued_document(self, document_id, data):
        """PUT changes on an issued document (guarded)."""
        self._check_send_allowed()
        return self._request("PUT", f"/issued_documents/{int(document_id)}", payload={"data": data})

    @api.model
    def send_e_invoice(self, document_id, dry_run=True):
        self._check_send_allowed()
        return self._request("POST", f"/issued_documents/{int(document_id)}/e_invoice/send",
                             payload={"options": {"dry_run": bool(dry_run)}})
