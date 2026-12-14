import json

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    fic_document_id = fields.Char("FIC document id", copy=False, readonly=True, index=True)
    fic_number = fields.Char("FIC number", copy=False, readonly=True)
    fic_ei_status = fields.Char("FIC e-invoice status", copy=False, readonly=True)

    # --- payload ------------------------------------------------------------
    def _fic_prepare_payload(self):
        """Build the FIC 'data' body for this invoice.

        UNVERIFIED against live FIC until tested on the trial company: the vat
        shape in items_list, payment_method and ei_data may need adjusting.
        """
        self.ensure_one()
        if self.move_type not in ("out_invoice", "out_refund"):
            raise UserError(_("Only customer invoices and credit notes can go to FIC."))
        partner = self.partner_id.commercial_partner_id
        country = partner.country_id
        items = []
        vat_ids = {}
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
            vat = line.tax_ids[:1].amount if line.tax_ids else 0.0
            if vat not in vat_ids:
                vat_ids[vat] = self.env["aba.fic.api"].fic_vat_id(vat)
            vat_dict = {"value": vat}
            if vat_ids[vat] is not None:
                vat_dict["id"] = vat_ids[vat]
            items.append({
                "name": line.name or (line.product_id.display_name or ""),
                "qty": line.quantity,
                "net_price": line.price_unit * (1 - (line.discount or 0.0) / 100.0),
                "vat": vat_dict,
            })
        entity = {
            "name": partner.name,
            "vat_number": (partner.vat or "").replace(" ", ""),
            "tax_code": partner.l10n_it_codice_fiscale or "",
            "address_street": partner.street or "",
            "address_postal_code": partner.zip or "",
            "address_city": partner.city or "",
            "address_province": partner.state_id.code or "",
            "country": "Italia" if country.code == "IT" else (country.name or ""),
            "e_invoice": True,
            "ei_code": partner.l10n_it_pa_index or "0000000",
            "certified_email": partner.l10n_it_pec_email or "",
        }
        return {
            "type": "invoice" if self.move_type == "out_invoice" else "credit_note",
            "entity": entity,
            "date": fields.Date.to_string(self.invoice_date or fields.Date.context_today(self)),
            "currency": {"id": self.currency_id.name},
            "language": {"code": "it", "name": "Italiano"},
            "items_list": items,
            "e_invoice": True,
            "ei_data": {"payment_method": self.l10n_it_payment_method or "MP05"},
        }

    # --- buttons ------------------------------------------------------------
    def action_fic_preview(self):
        """Show the payload that would be sent. Sends nothing."""
        for move in self:
            payload = move._fic_prepare_payload()
            text = json.dumps(payload, ensure_ascii=False, indent=1)
            move.message_post(body=Markup("%s<pre>%s</pre>") % (_("FIC payload preview (nothing sent):"), text))
        return True

    def action_fic_send(self):
        """Create the document in FIC (FIC assigns the legal number)."""
        api = self.env["aba.fic.api"]
        for move in self:
            if move.fic_document_id:
                raise UserError(_("%s is already in Fatture in Cloud.", move.name))
            if move.state != "posted":
                raise UserError(_("Post the invoice before sending it to Fatture in Cloud."))
            data = api.create_issued_document(move._fic_prepare_payload()).get("data") or {}
            doc_id = data.get("id")
            if not doc_id:
                raise UserError(_("Fatture in Cloud answered without a document id: %s", data))
            number = f"{data.get('number', '')}{data.get('numeration') or ''}"
            move.write({"fic_document_id": str(doc_id), "fic_number": number})
            move.message_post(body=_("Created in Fatture in Cloud: document %(id)s, number %(num)s.",
                                     id=doc_id, num=number))
        return True

    def action_fic_send_sdi(self):
        """Ask FIC to send the e-invoice to SdI (dry run unless aba_fic.sdi_dry_run is 0)."""
        api = self.env["aba.fic.api"]
        dry = api._icp().get_param("aba_fic.sdi_dry_run") != "0"
        for move in self:
            if not move.fic_document_id:
                raise UserError(_("Create the document in Fatture in Cloud first."))
            api.send_e_invoice(move.fic_document_id, dry_run=dry)
            move.message_post(body=_("Sent to SdI through Fatture in Cloud (%s).",
                                     _("dry run, nothing really sent") if dry else _("real sending")))
        return True

    def action_fic_refresh_status(self):
        """Read the SdI status back from FIC."""
        api = self.env["aba.fic.api"]
        for move in self.filtered("fic_document_id"):
            data = api.get_issued_document(move.fic_document_id).get("data") or {}
            move.fic_ei_status = data.get("ei_status") or ""
        return True
