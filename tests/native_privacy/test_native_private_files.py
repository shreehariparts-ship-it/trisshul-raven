"""Disposable-site native route tests; never install on a production site.

No mocked permissions, DB, file IO, framework, clock, or response objects.
Only the candidate's release switch is activated inside a test context.
"""
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime
from frappe.utils.response import download_private_file
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request
from werkzeug.exceptions import Forbidden

from raven import intake_privacy as policy


class TestNativePrivateFiles(IntegrationTestCase):
    """Exercise the real File owner shortcut and real native route response."""

    def setUp(self):
        super().setUp()
        self.assertTrue(frappe.conf.get("allow_tests"))
        self.assertTrue(frappe.local.site.startswith("privacy."))
        self.assertFalse(policy.INTEGRATION_ACCEPTED)
        self.old_actor = frappe.session.user
        frappe.set_user("Administrator")
        self.release = patch.object(policy, "INTEGRATION_ACCEPTED", True)
        self.release.start()
        self.old_flag = frappe.conf.get("trisshul_intake_privacy_enabled")
        frappe.conf.trisshul_intake_privacy_enabled = True
        self.addCleanup(self.restore_context)
        self.assert_native_schema()
        from raven.tests import before_tests
        before_tests()
        self.create_fixtures()

    def restore_context(self):
        frappe.set_user(self.old_actor)
        frappe.conf.trisshul_intake_privacy_enabled = self.old_flag
        self.release.stop()

    def assert_native_schema(self):
        expected = {"Raven Channel": {"trisshul_intake_policy": "Check", "trisshul_project": "Link",
                                      "trisshul_category": "Select"},
                    "Raven Message": {"trisshul_original_creation": "Datetime"}}
        for doctype, fields in expected.items():
            for fieldname, fieldtype in fields.items():
                field = frappe.get_meta(doctype).get_field(fieldname)
                self.assertIsNotNone(field, f"Install/migrate native field: {doctype}.{fieldname}")
                self.assertEqual(field.fieldtype, fieldtype)
                self.assertTrue(frappe.db.has_column(doctype, fieldname))
                self.assertFalse(frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": fieldname}))

    def create_fixtures(self):
        token = uuid4().hex[:10]
        self.staff = f"native-owner-{token}@example.invalid"
        frappe.get_doc({"doctype": "User", "email": self.staff, "first_name": "Synthetic owner",
                        "send_welcome_email": 0, "roles": [{"role": "Raven User"}]}).insert()
        # Native Company creates a Goods In Transit warehouse; seed its real linked master.
        if not frappe.db.exists("Warehouse Type", "Transit"):
            frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert()
        company = frappe.get_doc({"doctype": "Company", "company_name": f"Privacy QA {token}",
                                  "abbr": token[:5], "default_currency": "USD", "country": "Kenya"}).insert()
        project = frappe.get_doc({"doctype": "Project", "project_name": f"Privacy QA {token}",
                                  "company": company.name, "users": [{"user": self.staff}]}).insert()
        workspace = frappe.get_doc({"doctype": "Raven Workspace", "workspace_name": f"Privacy QA {token}",
                                    "type": "Public"}).insert()
        # Native channel membership requires explicit workspace membership first.
        frappe.get_doc({"doctype": "Raven Workspace Member", "workspace": workspace.name,
                        "user": self.staff}).insert()
        channel = frappe.get_doc({"doctype": "Raven Channel", "channel_name": f"privacy-{token}",
                                  "type": "Private", "workspace": workspace.name,
                                  "trisshul_intake_policy": 1, "trisshul_project": project.name,
                                  "trisshul_category": "Delivery"}).insert()
        frappe.get_doc({"doctype": "Raven Channel Member", "channel_id": channel.name,
                        "user_id": self.staff, "last_visit": now_datetime()}).insert()
        self.file = frappe.get_doc({"doctype": "File", "file_name": f"synthetic-{token}.txt",
                                   "is_private": 1, "content": b"SYNTHETIC PRIVATE EVIDENCE"}).insert()
        self.message = frappe.get_doc({"doctype": "Raven Message", "channel_id": channel.name,
                                       "message_type": "File", "file": self.file.file_url,
                                       "text": "Synthetic private evidence"}).insert()
        # Trusted fixture maintenance establishes a real owner shortcut; no permission bypass.
        frappe.db.set_value("File", self.file.name, "owner", self.staff)
        self.file.reload()
        frappe.set_user(self.staff)

    @contextmanager
    def native_response(self, headers=None, method="GET"):
        old_request = getattr(frappe.local, "request", None)
        old_form = frappe.local.form_dict
        request = Request(EnvironBuilder(path=self.file.file_url, method=method, headers=headers).get_environ())
        frappe.local.request = request
        frappe.local.form_dict = frappe._dict()
        response = None
        try:
            response = download_private_file(self.file.file_url)
            yield request, response
        finally:
            if response is not None:
                response.close()
            frappe.local.request = old_request
            frappe.local.form_dict = old_form

    def age_fixture(self):
        # Historical synthetic fixture only, not a mocked clock or client-supplied timestamp.
        frappe.db.set_value("Raven Message", self.message.name, "trisshul_original_creation",
                            now_datetime() - timedelta(hours=25))

    def test_current_owner_native_file_still_works(self):
        self.assertTrue(self.file.is_downloadable())
        self.assertIsNone(policy.private_file_permission(self.file, ptype="read"))
        with self.native_response() as (request, response):
            policy.protect_private_file_response(response, request)
            response.direct_passthrough = False
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_data(), b"SYNTHETIC PRIVATE EVIDENCE")
            self.assertIn("no-store", response.headers["Cache-Control"])

    def test_expired_owner_cannot_download_prepared_native_response(self):
        self.age_fixture()
        # Native File owner can still pass, so the additional route boundary is essential.
        self.assertTrue(self.file.is_downloadable())
        self.assertFalse(policy.private_file_permission(self.file, ptype="read"))
        cases = [("GET", {}), ("HEAD", {}), ("GET", {"Range": "bytes=0-8"}),
                 ("GET", {"X-Use-X-Accel-Redirect": "1"})]
        for method, headers in cases:
            with self.subTest(method=method, headers=headers):
                with self.native_response(headers, method) as (request, response):
                    policy.protect_private_file_response(response, request)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.get_data(), b"")
                    for name in ("X-Accel-Redirect", "X-Sendfile", "Content-Range", "ETag", "Accept-Ranges"):
                        self.assertNotIn(name, response.headers)

    def test_default_off_denies_staff_file(self):
        with patch.object(policy, "INTEGRATION_ACCEPTED", False):
            self.assertFalse(policy.private_file_permission(self.file, ptype="read"))

    def test_guest_native_authorization_is_not_bypassed(self):
        frappe.set_user("Guest")
        self.assertFalse(self.file.is_downloadable())
        with self.assertRaises(Forbidden):
            with self.native_response():
                self.fail("Guest reached native private file response")
