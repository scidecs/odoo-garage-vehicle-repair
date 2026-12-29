# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError


class GarageSend(models.TransientModel):
    _name = "garage.send"
    _description = "Send an estimate"

    job_id = fields.Many2one("garage.job", required=True, readonly=True, ondelete="cascade")
    email = fields.Char(related="job_id.partner_id.email", string="Email")
    url = fields.Char(related="job_id.estimate_url", string="Link")
    message = fields.Text(compute="_compute_message", store=True, readonly=False)

    @api.depends("job_id")
    def _compute_message(self):
        for send in self:
            send.message = self.env._("Hello %(name)s, the estimate for your vehicle %(plate)s is ready. Please approve or decline each item:",
                                      name=send.job_id.partner_id.name or "", plate=send.job_id.plate or "")

    def action_email(self):
        self.ensure_one()
        job = self.job_id
        job._check_advisor()
        if not job.partner_id.email:
            raise UserError(self.env._("%s has no email address. Copy the link instead.", job.partner_id.display_name))
        # Not through the message log: everybody who works on the job reads that, and the link is for the customer only.
        mail = self.env["mail.mail"].sudo().create({
            "subject": self.env._("Estimate %s", job.name), "auto_delete": True,
            "email_from": self.env.user.email_formatted or job.company_id.email_formatted, "recipient_ids": [(6, 0, job.partner_id.ids)],
            "body_html": Markup("<p>%s</p><p><a href=\"%s\">%s</a></p><p>%s</p>") % (
                self.message or "", job.estimate_url, self.env._("Open the estimate"), job.company_id.name)})
        try:
            mail.send(raise_exception=True)
        except Exception as err:
            raise UserError(self.env._("The email could not be sent. Check the mail server, or copy the link instead.")) from err
        job.message_post(body=self.env._("The estimate was emailed to %s.", job.partner_id.email), subtype_xmlid="mail.mt_note")
        job._estimate_sent()
        return {"type": "ir.actions.act_window_close"}

    def action_sent_myself(self):
        """The advisor copied the link into another app."""
        self.ensure_one()
        self.job_id._check_advisor()
        self.job_id._estimate_sent()
        return {"type": "ir.actions.act_window_close"}
