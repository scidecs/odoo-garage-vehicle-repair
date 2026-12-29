# -*- coding: utf-8 -*-
import re

from odoo import http
from odoo.tests import HttpCase, tagged

from .common import GarageMixin


@tagged("post_install", "-at_install")
class TestEstimatePage(GarageMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_garage()

    def setUp(self):
        super().setUp()
        self.job = self._job(self.pads, self.wipers, internal_note="Pays late")
        self.job.action_send_estimate()
        self.env["garage.send"].with_user(self.advisor).create({"job_id": self.job.id}).action_sent_myself()
        self.url = "/garage/estimate/%s" % self.job.access_token
        self.authenticate(None, None)

    def _token(self):
        return self.csrf_token() if hasattr(self, "csrf_token") else http.Request.csrf_token(self)

    def _post(self, url=None, csrf=True, **data):
        page = self.url_open(self.url).text
        found = re.search(r'name="key" value="([^"]*)"', page)
        values = dict({"key": found.group(1) if found else ""}, **data)
        if csrf:
            values["csrf_token"] = re.search(r'name="csrf_token" value="([^"]*)"', page).group(1) if 'name="csrf_token"' in page else self._token()
        return self.url_open((url or self.url) + "/answer", data=values)

    def test_what_the_customer_sees(self):
        self.job.write({"inspection_ids": [(0, 0, {"name": "Front pads", "result": "urgent", "note": "1 mm left"}), (0, 0, {"name": "Horn", "result": "good"})]})
        response = self.url_open(self.url)
        self.assertEqual(response.status_code, 200)
        for text in ("Brake pads", "88.00", "MH 12-AB 1234", "1 mm left"):
            self.assertIn(text, response.text)
        for text in ("Pays late", "Horn", "50.00", "555 0101"):
            self.assertNotIn(text, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_answer(self):
        pads, wipers = self.job.line_ids
        response = self._post(name="Nadia  Rahman", **{"line_%s" % pads.id: "yes", "line_%s" % wipers.id: "no"})
        self.assertEqual(response.status_code, 200)
        self.job.invalidate_recordset()
        (pads | wipers).invalidate_recordset()
        self.assertEqual((pads.decision, wipers.decision, pads.decided_by), ("approved", "declined", "Nadia Rahman"))
        self.assertEqual(self.job.amount_approved, 88)
        self.assertTrue(self.job.answered_on)
        self.assertEqual(self.job.activity_ids.user_id, self.advisor)
        # A second answer changes nothing
        self._post(name="Somebody", **{"line_%s" % wipers.id: "yes"})
        wipers.invalidate_recordset()
        self.assertEqual(wipers.decision, "declined")

    def test_incomplete_or_outdated_answer(self):
        pads, wipers = self.job.line_ids
        both = {"line_%s" % pads.id: "yes", "line_%s" % wipers.id: "yes"}
        self.assertIn("type your name", self._post(name=" ", **both).text)
        self.assertIn("Yes or No for every item", self._post(name="Nadia", **{"line_%s" % pads.id: "yes"}).text)
        self.assertIn("was changed while", self._post(name="Nadia", key="old", **both).text)
        seen = self.job._pending_key()
        pads.write({"quantity": 0.5, "price_unit": 160})  # the same total, but not what was read
        self.assertEqual(self.job.amount_total, 110)
        self.assertIn("was changed while", self._post(name="Nadia", key=seen, **both).text)
        self.assertEqual(set(self.job.line_ids.mapped("decision")), {"pending"})

    def test_line_of_another_job(self):
        other = self._job(self.pads)
        pads, wipers = self.job.line_ids
        self._post(name="Nadia", **{"line_%s" % pads.id: "no", "line_%s" % wipers.id: "no", "line_%s" % other.line_ids.id: "yes"})
        other.line_ids.invalidate_recordset()
        self.assertEqual(other.line_ids.decision, "pending")

    def test_wrong_old_and_cancelled_links(self):
        for token in ("x", "a" * 32, "%25", "a" * 200):
            self.assertEqual(self.url_open("/garage/estimate/%s" % token).status_code, 404)
        self.job.action_new_link()
        self.assertEqual(self.url_open(self.url).status_code, 404)
        new = "/garage/estimate/%s" % self.job.access_token
        self.assertEqual(self.url_open(new).status_code, 200)
        self.job.action_cancel()
        self.assertEqual(self.url_open(new).status_code, 404)

    def test_link_ends_with_the_delivery(self):
        self.job.action_approve_all()
        self.assertIn("Thank you", self.url_open(self.url).text)
        self.job.line_ids.write({"kind": "labour"})
        self.job.action_start()
        self.job.action_ready()
        self.job.action_invoice()
        self.job.action_deliver()
        self.assertEqual(self.url_open(self.url).status_code, 404)

    def test_photos(self):
        pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        findings = self.env["garage.inspection.line"].create([
            {"job_id": self.job.id, "name": "Pads", "result": "urgent", "photo": pixel}, {"job_id": self.job.id, "name": "Seat", "result": "good", "photo": pixel}])
        other = self.env["garage.inspection.line"].create({"job_id": self._job().id, "name": "Pads", "result": "urgent", "photo": pixel})
        status = lambda finding: self.url_open("%s/photo/%s" % (self.url, finding.id)).status_code
        self.assertEqual([status(findings[0]), status(findings[1]), status(other)], [200, 404, 404])
