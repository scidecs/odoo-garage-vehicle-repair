# -*- coding: utf-8 -*-
"""The estimate page behind the link. No login: whoever has the link can answer, so it shows only what is on the estimate."""
import hmac

from odoo import http
from odoo.http import request


class GarageEstimate(http.Controller):

    def _job(self, token):
        if not isinstance(token, str) or not 20 <= len(token) <= 64:
            return None
        job = request.env["garage.job"].sudo().search([("access_token", "=", token), ("state", "!=", "cancelled")], limit=1)
        return job if job and hmac.compare_digest(job.access_token, token) else None

    def _page(self, job, token, problem=None):
        job = job.with_context(lang=job.partner_id.lang or job.company_id.partner_id.lang or "en_US")
        lines = job.line_ids
        response = request.render("scidecs_garage.estimate_page", {
            "job": job, "token": token, "problem": problem, "pending": lines.filtered(lambda line: line.decision == "pending"),
            "decided": lines.filtered(lambda line: line.decision != "pending"),
            "findings": job.inspection_ids.filtered(lambda finding: finding.result in ("soon", "urgent")), "key": job._pending_key()})
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex"
        return response

    @http.route("/garage/estimate/<string:token>", type="http", auth="public", methods=["GET"], sitemap=False)
    def show(self, token, **_kw):
        job = self._job(token)
        return self._page(job, token) if job else request.not_found()

    @http.route("/garage/estimate/<string:token>/answer", type="http", auth="public", methods=["POST"], sitemap=False)
    def answer(self, token, name="", key="", **post):
        job = self._job(token)
        if not job:
            return request.not_found()
        request.env.cr.execute("SELECT id FROM garage_job WHERE id = %s FOR UPDATE", (job.id,))
        job.invalidate_recordset()
        job.line_ids.invalidate_recordset()
        pending = job.line_ids.filtered(lambda line: line.decision == "pending")
        who = " ".join(name.split())[:80]
        if not pending or job.state == "delivered":
            return request.redirect("/garage/estimate/%s" % token)
        if key != job._pending_key():
            return self._page(job, token, "changed")
        if not who:
            return self._page(job, token, "name")
        answers = {line.id: post.get("line_%s" % line.id) for line in pending}
        if any(value not in ("yes", "no") for value in answers.values()):
            return self._page(job, token, "missing")
        job._answered([line_id for line_id, value in answers.items() if value == "yes"], who)
        return request.redirect("/garage/estimate/%s" % token)

    @http.route("/garage/estimate/<string:token>/photo/<int:finding_id>", type="http", auth="public", methods=["GET"], sitemap=False)
    def photo(self, token, finding_id, **_kw):
        """Photos of findings on this estimate, nothing else."""
        job = self._job(token)
        finding = job.inspection_ids.filtered(lambda f: f.id == finding_id and f.result in ("soon", "urgent") and f.photo) if job else None
        if not finding:
            return request.not_found()
        return request.env["ir.binary"].sudo()._get_image_stream_from(finding, "photo").get_response()
