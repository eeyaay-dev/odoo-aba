{
    "name": "ABA Web Agency – Fatture in Cloud link",
    "version": "19.0.0.3.1",
    "summary": "Send customer invoices from Odoo to Fatture in Cloud (SdI) and read supplier e-invoices back",
    "description": """
Own connector between Odoo and Fatture in Cloud (API v2).

Customer invoices are created in Odoo and sent to FIC, which assigns the legal
number and sends them to SdI. Supplier e-invoices received by FIC are read back
as draft vendor bills.

SAFE BY DEFAULT: nothing is sent unless the system parameter aba_fic.allow_send
is set to 1. The access token is entered by an administrator in the database
(system parameter aba_fic.access_token), never stored in the repository.
""",
    "author": "EEY AAY",
    "category": "Accounting/Localizations",
    "license": "OEEL-1",
    "depends": ["account", "l10n_it_edi"],
    "data": [
        "security/ir.model.access.csv",
        "views/account_move_views.xml",
        "views/fic_connection_views.xml",
    ],
    "installable": True,
    "application": False,
}
