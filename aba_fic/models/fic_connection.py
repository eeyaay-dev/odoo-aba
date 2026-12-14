from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class FicConnection(models.TransientModel):
    """Small screen under Accounting > Configuration > Fatture in Cloud."""
    _name = "aba.fic.connection"
    _description = "Fatture in Cloud connection"

    token_set = fields.Boolean("Token set", compute="_compute_status")
    company_id_value = fields.Char("Company id", compute="_compute_status")
    allow_send = fields.Boolean("Sending enabled", compute="_compute_status")
    result = fields.Text("Result", readonly=True)

    @api.depends_context("uid")
    def _compute_status(self):
        icp = self.env["aba.fic.api"]._icp()
        for rec in self:
            rec.token_set = bool(icp.get_param("aba_fic.access_token"))
            rec.company_id_value = icp.get_param("aba_fic.company_id") or ""
            rec.allow_send = icp.get_param("aba_fic.allow_send") == "1"

    def _check_admin(self):
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Only administrators can change the Fatture in Cloud connection."))

    def action_fetch_company(self):
        """Read the company from FIC with the token and store its id."""
        self._check_admin()
        api = self.env["aba.fic.api"]
        companies = api.fetch_companies()
        if not companies:
            raise UserError(_("The token works but no company is attached to it."))
        names = ", ".join(f"{c.get('id')} ({c.get('name')})" for c in companies)
        if len(companies) == 1:
            api._icp().set_param("aba_fic.company_id", str(companies[0]["id"]))
            self.result = _("Company set: %s", names)
        else:
            self.result = _("Several companies found, set aba_fic.company_id by hand: %s", names)
        return self._reopen()

    def action_check_connection(self):
        """Count the supplier documents visible with the token (read-only)."""
        self._check_admin()
        data = self.env["aba.fic.api"].list_received_documents(page=1, per_page=5)
        total = (data.get("pagination") or {}).get("total")
        self.result = _("Connection OK. Supplier documents found: %s.", total if total is not None else len(data.get("data", [])))
        return self._reopen()

    def action_check_vat_types(self):
        """Show what FIC answers on its VAT type list (used to put the right id on invoice lines)."""
        self._check_admin()
        api = self.env["aba.fic.api"]
        try:
            data = api._request("GET", "/info/vat_types").get("data") or []
        except UserError as exc:
            self.result = _("FIC refused the VAT type list: %s", exc.args[0] if exc.args else exc)
            return self._reopen()
        rows = ", ".join(f"id {v.get('id')}: {v.get('value')}% {v.get('description') or ''}".strip() for v in data[:12])
        self.result = _("VAT types found: %(n)s. %(rows)s", n=len(data), rows=rows)
        return self._reopen()

    def action_pull_received(self):
        """Create DRAFT vendor bills from the supplier documents in FIC (max 50, skips known ones)."""
        self._check_admin()
        api = self.env["aba.fic.api"]
        Move = self.env["account.move"]
        data = api.list_received_documents(page=1, per_page=50).get("data", [])
        created = skipped = 0
        for doc in data:
            doc_id = str(doc.get("id"))
            if Move.search_count([("fic_document_id", "=", doc_id), ("move_type", "=", "in_invoice")]):
                skipped += 1
                continue
            entity = doc.get("entity") or {}
            vat = (entity.get("vat_number") or "").replace(" ", "")
            partner = self.env["res.partner"]
            if vat:
                partner = partner.search([("vat", "ilike", vat)], limit=1)
            if not partner and entity.get("name"):
                partner = partner.search([("name", "=ilike", entity["name"])], limit=1)
            if not partner and entity.get("name"):
                partner = partner.create({"name": entity["name"], "vat": vat or False, "supplier_rank": 1})
            net = float(doc.get("amount_net") or 0.0)
            vat_amount = float(doc.get("amount_vat") or 0.0)
            tax_ids = []
            if net and vat_amount:
                rate = round(vat_amount / net * 100)
                tax = self.env["account.tax"].search([
                    ("type_tax_use", "=", "purchase"), ("amount_type", "=", "percent"),
                    ("amount", "=", rate), ("name", "not like", "RC"), ("name", "not like", "SP"),
                    ("name", "not like", "deduct"), ("name", "not like", "non-"),
                ], limit=1)
                if tax:
                    tax_ids = [tax.id]
                withholding = float(doc.get("amount_withholding_tax") or 0.0)
                if withholding:
                    pct = round(withholding / net * 100)
                    rit = self.env["account.tax"].search([
                        ("type_tax_use", "=", "purchase"), ("amount", "=", -pct),
                        ("l10n_it_withholding_type", "in", ("RT01", "RT02"))], limit=1)
                    if rit:
                        tax_ids.append(rit.id)
            Move.create({
                "move_type": "in_invoice",
                "partner_id": partner.id or False,
                "invoice_date": doc.get("date") or False,
                "invoice_date_due": doc.get("next_due_date") or False,
                "ref": doc.get("invoice_number") or doc_id,
                "fic_document_id": doc_id,
                "invoice_line_ids": [(0, 0, {
                    "name": doc.get("description") or _("Fatture in Cloud document %s", doc_id),
                    "quantity": 1,
                    "price_unit": net,
                    "tax_ids": [(6, 0, tax_ids)],
                })],
            })
            created += 1
        self.result = _("Draft vendor bills created: %(c)s. Already present: %(s)s. Taxes are guessed from the VAT amount: check them before posting.", c=created, s=skipped)
        return self._reopen()

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
