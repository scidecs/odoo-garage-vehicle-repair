# -*- coding: utf-8 -*-
from odoo import _
from odoo import api, fields, models
from odoo.exceptions import UserError

from .compat import refuse_values, without_defaults


class GarageInspectionLine(models.Model):
    _name = "garage.inspection.line"
    _description = "Inspection result"
    _order = "job_id, sequence, id"

    job_id = fields.Many2one("garage.job", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="job_id.company_id", store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Point", required=True)
    area = fields.Char()
    result = fields.Selection([("good", "Good"), ("soon", "Soon"), ("urgent", "Urgent"), ("none", "Not checked")])
    note = fields.Char(string="Finding")
    photo = fields.Image(max_width=1600, max_height=1600)
    product_id = fields.Many2one("product.product", string="Usual Repair")
    line_id = fields.Many2one("garage.job.line", string="Estimate Item", readonly=True, copy=False, ondelete="set null")

    def _check_open(self):
        for finding in self:
            if finding.job_id.state in ("delivered", "cancelled"):
                raise UserError(_("%s is closed. The inspection can't be changed.", finding.job_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                refuse_values(self, vals, {"line_id"})
            self = without_defaults(self, {"line_id"})
        findings = super().create(vals_list)
        findings._check_open()
        return findings

    def write(self, vals):
        if not self.env.su:
            refuse_values(self, vals, {"line_id", "job_id"})
        self._check_open()
        return super().write(vals)

    def unlink(self):
        self._check_open()
        return super().unlink()

    def action_offer(self):
        """Put the finding on the estimate."""
        for finding in self:
            if finding.line_id:
                raise UserError(_("%s is already on the estimate.", finding.name))
            text = finding.product_id.display_name or finding.name
            if finding.note:
                text = "%s: %s" % (text, finding.note)
            finding.sudo().line_id = self.env["garage.job.line"].create(
                {"job_id": finding.job_id.id, "product_id": finding.product_id.id, "name": text, "urgency": "urgent" if finding.result == "urgent" else "soon"})
        return True
