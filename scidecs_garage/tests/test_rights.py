# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from .common import GarageMixin


@tagged("post_install", "-at_install")
class TestGarageRights(GarageMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_garage()

    def test_no_role_no_garage(self):
        job = self._job(self.pads)
        for record in (job, self.vehicle, job.line_ids):
            with self.assertRaises(AccessError):
                record.with_user(self.outsider).read(["display_name"])

    def test_technician_sets_no_price_and_no_answer(self):
        job = self._job(self.pads).with_user(self.technician)
        for vals in ({"price_unit": 1}, {"discount": 50}, {"decision": "approved"}, {"tax_ids": [Command.clear()]}):
            with self.assertRaises(AccessError):
                job.line_ids.write(vals)
            with self.assertRaises(AccessError):
                job.line_ids.create(dict({"job_id": job.id, "product_id": self.pads.id}, **vals))
        found = job.line_ids.create({"job_id": job.id, "product_id": self.wipers.id})  # a finding of the technician
        self.assertEqual((found.price_unit, found.decision), (20, "pending"))
        for action in ("action_approve_all", "action_send_estimate", "action_invoice", "action_cancel", "action_new_link"):
            with self.assertRaises(AccessError):
                getattr(job, action)()

    def test_technician_does_not_see_cost_or_link(self):
        job = self._job(self.pads)
        job.action_send_estimate()
        for record, name in ((job.line_ids, "cost"), (job.line_ids, "margin"), (job, "access_token"), (job, "estimate_url")):
            with self.assertRaises(AccessError):
                record.with_user(self.technician).read([name])
        with self.assertRaises(AccessError):
            job.line_ids.with_user(self.advisor).read(["cost"])
        self.assertEqual(job.line_ids.with_user(self.manager).margin, 30)

    def test_the_link_is_not_in_the_message_log(self):
        job = self._job(self.pads)
        job.action_send_estimate()
        self.env["garage.send"].with_user(self.advisor).create({"job_id": job.id}).action_email()
        self.assertEqual(job.state, "estimate")
        self.assertNotIn(job.access_token, " ".join(job.message_ids.mapped("body")))

    def test_fields_nobody_types(self):
        job = self._job(self.pads)
        for user in (self.technician, self.advisor, self.manager):
            with self.assertRaises(AccessError):
                job.with_user(user).write({"state": "delivered"})
            job.line_ids.with_user(user).write({"fitted": True})
            self.assertFalse(job.line_ids.fitted)
        job.line_ids.write({"decided_by": "The customer"})
        self.assertFalse(job.line_ids.decided_by)
        made = self.env["garage.job.line"].with_user(self.advisor).create({"job_id": job.id, "product_id": self.pads.id, "decision": "approved", "decided_by": "Nadia"})
        self.assertEqual(made.decided_by, "Advisor")

    def test_approved_quantity_raised_by_the_technician(self):
        job = self._job(self.pads)
        job.action_approve_all()
        job.line_ids.with_user(self.technician).quantity = 4
        self.assertEqual(job.line_ids.decision, "pending")

    def test_two_companies(self):
        other = self.env["res.company"].create({"name": "Second Garage"})
        stranger = self._user("stranger", "scidecs_garage.group_garage_manager", companies=other)
        job = self._job(self.pads)
        self.assertFalse(self.env["garage.job"].with_user(stranger).search([]))
        with self.assertRaises(AccessError):
            job.with_user(stranger).read(["name"])
        twin = self.env["garage.vehicle"].with_user(stranger).create({"plate": "MH 12 AB 1234", "partner_id": self.owner.id})  # the same car may visit both
        self.assertEqual(twin.company_id, other)
        with self.assertRaises(UserError), self.env.cr.savepoint():  # not readable, or of another company
            self.env["garage.job"].with_user(self.advisor).create({"vehicle_id": twin.id, "request": "x"})

    def test_delete(self):
        job = self._job(self.pads)
        with self.assertRaises(AccessError):
            job.with_user(self.advisor).unlink()
        job.action_approve_all()
        job.action_start()
        job.line_ids.action_fit()
        with self.assertRaises(UserError):
            job.with_user(self.manager).unlink()
