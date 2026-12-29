# -*- coding: utf-8 -*-
{
    "name": "Garage & Vehicle Repair",
    "summary": "Job cards, inspection and estimates customers approve by phone",
    "description": """
Garage & Vehicle Repair
=======================
Job cards, inspection and estimates customers approve by phone. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "18.0.1.0.0",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-garage-vehicle-repair",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "product", "stock", "account"],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/garage_data.xml",
        "report/garage_reports.xml",
        "views/estimate_page.xml",
        "views/garage_wizard_views.xml",
        "views/garage_vehicle_views.xml",
        "views/garage_job_views.xml",
        "views/garage_setup_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
