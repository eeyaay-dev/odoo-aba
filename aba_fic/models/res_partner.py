from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    fic_client_id = fields.Char("FIC client id", copy=False, readonly=True)
