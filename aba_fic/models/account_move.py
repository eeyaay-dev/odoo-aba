from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    fic_document_id = fields.Char("FIC document id", copy=False, readonly=True)
    fic_number = fields.Char("FIC number", copy=False, readonly=True)
    fic_ei_status = fields.Char("FIC e-invoice status", copy=False, readonly=True)

    def _fic_prepare_payload(self):
        """Build the FIC 'data' body for this invoice.

        UNVERIFIED against live FIC: items vat shape, payment_method and ei_data
        need checking on a test company before enabling sending.
        """
        self.ensure_one()
        if self.move_type not in ("out_invoice", "out_refund"):
            raise UserError(_("Only customer invoices and credit notes can go to FIC."))
        partner = self.partner_id.commercial_partner_id
        items = []
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
            vat = line.tax_ids[:1].amount if line.tax_ids else 0.0
            items.append({
                "name": line.name or (line.product_id.display_name or ""),
                "qty": line.quantity,
                "net_price": line.price_unit * (1 - (line.discount or 0.0) / 100.0),
                "vat": {"value": vat},
            })
        return {
            "type": "invoice" if self.move_type == "out_invoice" else "credit_note",
            "entity": {
                "name": partner.name,
                "vat_number": partner.vat or "",
                "tax_code": partner.l10n_it_codice_fiscale or "",
                "e_invoice": True,
                "ei_code": partner.l10n_it_pa_index or "0000000",
                "certified_email": partner.l10n_it_pec_email or "",
            },
            "date": fields.Date.to_string(self.invoice_date or fields.Date.context_today(self)),
            "currency": {"id": self.currency_id.name},
            "language": {"code": "it", "name": "Italiano"},
            "items_list": items,
            "e_invoice": True,
        }

    def action_fic_preview(self):
        """Show the payload that would be sent. Sends nothing."""
        for move in self:
            payload = move._fic_prepare_payload()
            move.message_post(body=_("FIC payload preview (nothing sent): %s", payload))
        return True
