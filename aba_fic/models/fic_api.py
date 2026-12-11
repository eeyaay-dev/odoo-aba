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
    Rate limits (private app, per company): 300 requests / 5 min,
    1,000 / hour, 40,000 / month. Keep calls few.
    """
    _name = "aba.fic.api"
    _description = "Fatture in Cloud API client"

    @api.model
    def _params(self):
        icp = self.env["ir.config_parameter"].sudo()
        token = icp.get_param("aba_fic.access_token")
        company = icp.get_param("aba_fic.company_id")
        if not token or not company:
            raise UserError(_("Fatture in Cloud is not configured (token or company id missing)."))
        return token, company

    @api.model
    def _request(self, method, path, payload=None, params=None):
        token, company = self._params()
        url = f"{API_BASE}/c/{company}{path}"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        resp = requests.request(method, url, json=payload, params=params,
                                headers=headers, timeout=TIMEOUT)
        if resp.status_code >= 400:
            # Never log the token; log status and FIC's error body only.
            _logger.warning("FIC %s %s -> %s %s", method, path, resp.status_code, resp.text[:500])
            raise UserError(_("Fatture in Cloud error %(code)s: %(body)s",
                              code=resp.status_code, body=resp.text[:500]))
        return resp.json()

    # --- read-only calls (safe) -------------------------------------------
    @api.model
    def list_received_documents(self, page=1, per_page=50):
        return self._request("GET", "/received_documents",
                             params={"type": "expense", "page": page, "per_page": per_page})

    @api.model
    def get_issued_document(self, document_id):
        return self._request("GET", f"/issued_documents/{int(document_id)}")

    # --- write calls (guarded) --------------------------------------------
    @api.model
    def _check_send_allowed(self):
        allowed = self.env["ir.config_parameter"].sudo().get_param("aba_fic.allow_send")
        if allowed != "1":
            raise UserError(_("Sending to Fatture in Cloud is disabled (aba_fic.allow_send is not 1)."))

    @api.model
    def create_issued_document(self, data):
        self._check_send_allowed()
        return self._request("POST", "/issued_documents", payload={"data": data})

    @api.model
    def send_e_invoice(self, document_id, dry_run=True):
        self._check_send_allowed()
        return self._request("POST", f"/issued_documents/{int(document_id)}/e_invoice/send",
                             payload={"options": {"dry_run": bool(dry_run)}})
