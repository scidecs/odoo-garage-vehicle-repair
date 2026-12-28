# -*- coding: utf-8 -*-
from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from ..models.compat import storable_values
from .common import GarageMixin


@tagged("post_install", "-at_install")
class TestGarageJob(GarageMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_garage()

    # ------------------------------------------------------------------ vehicles and intake
    def test_plate_is_one_vehicle_however_it_is_typed(self):
        Vehicle = self.env["garage.vehicle"]
        self.assertEqual(Vehicle._find_plate("mh12ab 1234"), self.vehicle)
        self.assertFalse(Vehicle._find_plate(" - "))
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            Vehicle.create({"plate": "MH12AB1234", "partner_id": self.owner.id})
        for vals in ({"plate": "--"}, {"plate": "A1", "year": "1200"}, {"plate": "A1", "year": "abcd"}, {"plate": "A1", "odometer": -1}):
            with self.assertRaises(ValidationError):
                Vehicle.create(dict({"partner_id": self.owner.id}, **vals))

    def _intake(self, **vals):
        intake = self.env["garage.intake"].with_user(self.advisor).create(dict({"request": "Oil service"}, **vals))
        return self.env["garage.job"].browse(intake.action_create()["res_id"])

    def test_intake_of_a_known_vehicle(self):
        job = self._intake(plate="mh 12 ab 1234", odometer=41000)
        self.assertEqual((job.vehicle_id, job.partner_id, job.advisor_id), (self.vehicle, self.owner, self.advisor))
        self.assertEqual(self.vehicle.odometer, 41000)
        self.assertRegex(job.name, r"^JC/\d{4}/\d{4}$")
        again = self.env["garage.intake"].with_user(self.advisor).create({"plate": "MH12AB1234", "request": "x"})
        self.assertEqual(again.open_job_id, job)

    def test_intake_of_a_new_vehicle(self):
        with self.assertRaises(UserError):
            self._intake(plate="KA 05 C 77")
        job = self._intake(plate="ka 05 c 77", partner_id=self.owner.id, make_id=self.make.id)
        self.assertEqual((job.plate, job.make_id), ("KA 05 C 77", self.make))
        with self.assertRaises(UserError):
            self._intake(plate="...", partner_id=self.owner.id)

    def test_lower_odometer_is_kept_on_the_job_only(self):
        self._job(odometer=100)
        self.assertEqual(self.vehicle.odometer, 40000)

    # ------------------------------------------------------------------ estimate
    def test_amounts(self):
        job = self._job(self.pads, self.labour)
        self.assertEqual((job.amount_untaxed, job.amount_tax, job.amount_total), (120, 12, 132))
        self.assertEqual(job.line_ids.mapped("kind"), ["part", "labour"])
        job.line_ids[0].write({"quantity": 2, "discount": 10})
        self.assertEqual((job.line_ids[0].amount_untaxed, job.amount_untaxed), (144, 184))
        job.line_ids[1].decision = "declined"
        self.assertEqual((job.amount_untaxed, job.amount_approved, job.pending_count), (144, 0, 1))

    def test_tax_included_in_the_price(self):
        self.tax.write({"price_include_override": "tax_included"} if "price_include_override" in self.tax._fields else {"price_include": True})
        job = self._job(self.pads)
        self.assertAlmostEqual(job.amount_total, 80)
        self.assertAlmostEqual(job.amount_untaxed, 72.73, 2)

    def test_line_without_product(self):
        job = self._job()
        line = self.env["garage.job.line"].with_user(self.advisor).create({"job_id": job.id, "name": "Welding", "price_unit": 30})
        self.assertEqual((line.kind, line.name, line.amount_total), ("labour", "Welding", 30))
        for vals in ({"quantity": 0}, {"discount": 101}, {"price_unit": -1}):
            with self.assertRaises(ValidationError):
                line.write(vals)

    def test_package(self):
        package = self.env["garage.package"].create({"name": "Brake service", "line_ids": [
            Command.create({"product_id": self.pads.id, "quantity": 2}), Command.create({"product_id": self.labour.id, "quantity": 1.5})]})
        job = self._job(package_id=package.id)
        job.action_add_package()
        self.assertEqual((job.amount_untaxed, job.package_id.id), (220, False))

    def test_inspection_to_estimate(self):
        checklist = self.env["garage.checklist"].create({"name": "Short", "point_ids": [
            Command.create({"name": "Front pads", "product_id": self.pads.id}), Command.create({"name": "Exhaust"})]})
        job = self._job(checklist_id=checklist.id)
        job.action_start_inspection()
        job.action_start_inspection()
        self.assertEqual(len(job.inspection_ids), 2)
        pads, exhaust = job.inspection_ids
        pads.write({"result": "urgent", "note": "1 mm left"})
        job.action_all_good()
        self.assertEqual((pads.result, exhaust.result), ("urgent", "good"))
        pads.action_offer()
        self.assertEqual((job.line_ids.product_id, job.line_ids.urgency, job.line_ids.price_unit), (self.pads, "urgent", 80))
        self.assertIn("1 mm left", job.line_ids.name)
        with self.assertRaises(UserError):
            pads.action_offer()

    def test_change_after_approval(self):
        job = self._job(self.pads)
        job.action_approve_all()
        line = job.line_ids
        self.assertEqual((line.decision, line.decided_by), ("approved", "Advisor"))
        line.price_unit = 70
        self.assertEqual(line.decision, "approved")  # cheaper is fine
        line.price_unit = 90
        self.assertEqual((line.decision, line.decided_by), ("pending", False))
        job.action_approve_all()
        line.name = "Something else"
        self.assertEqual(line.decision, "pending")

    # ------------------------------------------------------------------ work, stock, invoice, delivery
    def test_whole_visit(self):
        job = self._job(self.pads, self.labour, self.wipers, odometer=42000)
        with self.assertRaises(UserError):
            job.with_user(self.technician).action_start()
        job.line_ids[:2].write({"decision": "approved"})
        job.line_ids[2].write({"decision": "declined"})
        job.with_user(self.technician).action_start()
        self.assertEqual((job.state, job.technician_id), ("work", self.technician))
        self.assertEqual(job.line_ids[1].technician_id, self.technician)
        with self.assertRaises(UserError):
            job.with_user(self.technician).action_ready()  # the pads are not fitted
        pads = job.line_ids[0]
        pads.with_user(self.technician).action_fit()
        self.assertEqual((self._stock(self.pads), pads.fitted, pads.technician_id), (4, True, self.technician))
        with self.assertRaises(UserError):
            pads.with_user(self.technician).action_fit()
        with self.assertRaises(UserError):
            pads.quantity = 2
        with self.assertRaises(UserError):
            job.line_ids[2].with_user(self.technician).action_fit()  # declined
        job.line_ids[1].with_user(self.technician).hours = 1.25
        job.with_user(self.technician).action_ready()
        with self.assertRaises(UserError):
            job.action_deliver()  # not invoiced
        invoice = self.env["account.move"].browse(job.action_invoice()["res_id"])
        self.assertEqual((invoice.amount_untaxed, invoice.amount_total, len(invoice.invoice_line_ids)), (120, 132, 2))
        self.assertEqual(invoice.partner_id, self.owner)
        with self.assertRaises(UserError):
            job.action_invoice()
        with self.assertRaises(UserError):
            pads.price_unit = 1
        invoice.action_post()
        job.write({"next_service_date": fields.Date.today() + timedelta(days=10), "next_service_odometer": 52000})
        job.action_deliver()
        self.assertEqual(job.state, "delivered")
        self.assertEqual((self.vehicle.next_service_odometer, self.vehicle.odometer), (52000, 42000))
        with self.assertRaises(UserError):
            self.env["garage.job.line"].with_user(self.advisor).create({"job_id": job.id, "product_id": self.pads.id})

    def test_take_out(self):
        job = self._job(self.pads)
        job.action_approve_all()
        job.action_start()
        job.line_ids.action_fit()
        with self.assertRaises(UserError):
            job.action_cancel()
        with self.assertRaises(UserError):
            job.line_ids.unlink()
        job.line_ids.action_take_out()
        self.assertEqual((self._stock(self.pads), job.line_ids.fitted), (5, False))
        job.action_cancel()
        self.assertEqual(job.state, "cancelled")
        job.action_reopen()
        self.assertEqual(job.state, "received")

    def test_part_with_serial_number(self):
        battery = self.env["product.product"].create(dict(storable_values(self.env), name="Battery", tracking="serial"))
        job = self._job(battery)
        job.action_approve_all()
        job.action_start()
        with self.assertRaises(UserError):
            job.line_ids.action_fit()

    def test_nothing_slips_through_at_the_end(self):
        job = self._job(self.labour)
        job.action_approve_all()
        job.action_start()
        job.action_ready()
        late = self.env["garage.job.line"].with_user(self.advisor).create({"job_id": job.id, "product_id": self.pads.id})
        self.env["account.move"].browse(job.action_invoice()["res_id"])
        with self.assertRaises(UserError):
            job.action_deliver()  # the pads wait for an answer
        late.decision = "approved"
        job.action_invoice()
        with self.assertRaises(UserError):
            job.action_deliver()  # and then they are not fitted
        job.action_back_to_work()
        late.action_fit()
        job.action_ready()
        job.action_deliver()
        job.next_service_date = "2030-01-15"
        self.assertEqual(str(self.vehicle.next_service_date), "2030-01-15")
        with self.assertRaises(UserError):
            job.write({"inspection_ids": [Command.create({"name": "Late finding"})]})

    def test_credit_note(self):
        job = self._job(self.labour)
        job.action_approve_all()
        job.action_start()
        invoice = self.env["account.move"].browse(job.action_invoice()["res_id"])
        invoice.action_post()
        refund = invoice._reverse_moves([{"invoice_date": fields.Date.today()}], cancel=True)
        self.assertEqual((refund.garage_job_id, invoice.payment_state), (job, "reversed"))
        self.assertFalse(job.line_ids.invoiced)
        again = self.env["account.move"].browse(job.action_invoice()["res_id"])
        self.assertEqual(again.amount_total, 44)
        self.assertTrue(job.line_ids.invoiced)

    def test_price_in_another_currency(self):
        other = self.env["res.currency"].with_context(active_test=False).search([("id", "!=", self.company.currency_id.id)], limit=1)
        other.active = True
        company = self.env["res.company"].create({"name": "Garage Abroad", "currency_id": other.id})
        self.env["res.currency.rate"].create({"currency_id": other.id, "company_id": company.id, "name": fields.Date.today(), "rate": 1})
        self.env["res.currency.rate"].create({"currency_id": self.company.currency_id.id, "company_id": company.id, "name": fields.Date.today(), "rate": 0.5})
        manager = self._user("abroad", "scidecs_garage.group_garage_manager", companies=company)
        product = self.env["product.product"].create({"name": "Bulb", "list_price": 10, "taxes_id": False})
        vehicle = self.env["garage.vehicle"].with_user(manager).create({"plate": "X 1", "partner_id": self.owner.id})
        job = self.env["garage.job"].with_user(manager).create({"vehicle_id": vehicle.id, "request": "Light"})
        line = self.env["garage.job.line"].with_user(manager).create({"job_id": job.id, "product_id": product.id})
        source = product.with_company(company).currency_id
        self.assertAlmostEqual(line.price_unit, source._convert(10, other, company, fields.Date.today()), 2)

    def test_cancelled_invoice_frees_the_items(self):
        job = self._job(self.labour)
        job.action_approve_all()
        job.action_start()
        invoice = self.env["account.move"].browse(job.action_invoice()["res_id"])
        self.assertTrue(job.line_ids.invoiced)
        invoice.button_cancel()
        self.assertFalse(job.line_ids.invoiced)
        self.assertTrue(job.to_invoice)

    def test_declined_items_come_back(self):
        first = self._job(self.wipers)
        first.line_ids.decision = "declined"
        second = self._job(self.pads)
        self.assertEqual(second.declined_line_ids, first.line_ids)
        self.assertFalse(first.declined_line_ids)
        self.wipers.list_price = 25
        first.line_ids.with_context(garage_job_id=second.id).action_offer_again()
        offered = second.line_ids - second.line_ids[0]
        self.assertEqual((offered.product_id, offered.price_unit, offered.decision), (self.wipers, 25, "pending"))
        second.invalidate_recordset()
        self.assertFalse(second.declined_line_ids)
        with self.assertRaises(UserError):
            first.line_ids.with_context(garage_job_id=second.id).action_offer_again()
        with self.assertRaises(UserError):
            first.line_ids.action_offer_again()

    def test_reminder(self):
        self._job(self.pads)
        Vehicle = self.env["garage.vehicle"]
        self.vehicle.next_service_date = fields.Date.today() + timedelta(days=60)
        Vehicle._cron_remind()
        self.assertFalse(self.vehicle.activity_ids)
        self.vehicle.next_service_date = fields.Date.today() + timedelta(days=5)
        Vehicle._cron_remind()
        Vehicle._cron_remind()
        self.assertEqual(self.vehicle.activity_ids.user_id, self.advisor)
        self.assertEqual(len(self.vehicle.activity_ids), 1)
        self.vehicle.activity_ids.unlink()
        self.advisor.active = False
        self.vehicle.next_service_date = fields.Date.today() + timedelta(days=6)
        Vehicle._cron_remind()
        self.assertTrue(self.vehicle.activity_ids.user_id.has_group("scidecs_garage.group_garage_manager"))

    def test_printouts(self):
        job = self._job(self.pads, belongings="Child seat")
        job.action_approve_all()
        job.write({"inspection_ids": [Command.create({"name": "Exhaust", "result": "soon", "note": "Rust"})]})
        for report, text in (("job_card", "Child seat"), ("estimate", "Brake pads"), ("inspection", "Rust")):
            html, _kind = self.env["ir.actions.report"].with_user(self.advisor)._render_qweb_html("scidecs_garage.action_report_%s" % report, job.ids)
            page = html.decode() if isinstance(html, bytes) else html
            self.assertIn(text, page)
            self.assertIn({"job_card": "Job Card", "estimate": "Estimate", "inspection": "Inspection"}[report], page)
