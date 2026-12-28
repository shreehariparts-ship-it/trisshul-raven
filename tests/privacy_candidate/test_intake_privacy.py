"""Local fake-framework policy tests; not live Frappe/File download acceptance."""
import ast
import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 28, 12)


class Doc(dict):
	__setattr__ = dict.__setitem__

	def __getattr__(self, key):
		return self.get(key)

	def get_doc_before_save(self):
		return self.get("_old")

	def as_dict(self):
		return dict(self)


class Denied(Exception):
	pass


class FakeFrappe(types.ModuleType):
	@property
	def conf(self):
		return self.local.conf

	@property
	def session(self):
		return self.local.session

	@property
	def db(self):
		return self.local.db


frappe = FakeFrappe("frappe")
frappe.local = types.SimpleNamespace(conf={}, session=Doc(user="staff"), db=Doc())
frappe._ = lambda message, *args, **kwargs: message
frappe._dict = Doc
frappe.PermissionError = Denied
frappe.local.conf = {}
frappe.local.session = Doc(user="staff")
frappe.throw = lambda message, *args: (_ for _ in ()).throw(Denied(message))
utils = types.ModuleType("frappe.utils")
utils.get_datetime = (
	lambda value: value if isinstance(value, datetime) else datetime.fromisoformat(value)
)
utils.now_datetime = lambda: NOW
sys.modules["frappe"] = frappe
sys.modules["frappe.utils"] = utils
rutils = types.ModuleType("raven.utils")
sys.modules["raven.utils"] = rutils
spec = importlib.util.spec_from_file_location("policy", ROOT / "raven/intake_privacy.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class PolicyTests(unittest.TestCase):
	def setUp(self):
		self.policy = dict(
			channel="private", project="PROJ-TEST", category="Delivery", invalid=False, thread=False
		)
		self.docs = {
			("Raven Channel", "private"): Doc(
				name="private",
				type="Private",
				is_direct_message=0,
				is_thread=0,
				trisshul_intake_policy=1,
				trisshul_project="PROJ-TEST",
				trisshul_category="Delivery",
			),
			("Raven Channel", "ordinary"): Doc(
				name="ordinary", type="Private", is_direct_message=0, is_thread=0
			),
			("Raven Message", "fresh"): self.message("fresh"),
			("Raven Message", "old"): self.message("old", NOW - timedelta(hours=24)),
		}
		self.project_users = {"staff"}
		self.members = {"staff", "manager"}
		self.scopes = []
		self.refs = []
		self.events = []
		self.base_permission = True
		frappe.local.conf = {}
		frappe.local.session = Doc(user="staff")
		p.INTEGRATION_ACCEPTED = False
		frappe.get_roles = lambda user: ["System Manager"] if user == "manager" else ["Raven User"]
		frappe.has_permission = (
			lambda doctype, **kwargs: self.base_permission
			if doctype == "Raven Message"
			else kwargs.get("user") == "manager"
		)
		frappe.get_doc = lambda doctype, name: self.docs[(doctype, name)]
		frappe.get_all = self.get_all
		frappe.local.db = Doc(
			has_column=lambda *args: True,
			exists=self.exists,
			get_value=self.get_value,
			escape=lambda x: repr(str(x)),
		)
		frappe.publish_realtime = lambda *args, **kwargs: self.events.append((args, kwargs))
		rutils.is_channel_member = lambda channel, user: channel == "private" and user in self.members

	def message(self, name, created=NOW):
		return Doc(
			name=name,
			channel_id="private",
			creation=created,
			trisshul_original_creation=created,
			owner="staff",
			file="/private/files/photo.jpg",
		)

	def enable(self):
		p.INTEGRATION_ACCEPTED = True
		frappe.local.conf = {"trisshul_intake_privacy_enabled": True}

	def exists(self, doctype, filters):
		if doctype == "Project User":
			return filters["user"] in self.project_users
		if doctype == "Raven Channel":
			return True
		return False

	def get_value(self, doctype, name, field):
		if doctype == "Project":
			return "TEL"
		if doctype == "Raven Message" and (doctype, name) in self.docs:
			return self.docs[doctype, name].get(field)
		return None

	def get_all(self, doctype, **kwargs):
		if doctype == "User Permission":
			return self.scopes
		if doctype == "Raven Channel Member":
			return [Doc(user_id=x) for x in self.members]
		if doctype == "File":
			return [Doc(is_private=1)]
		if doctype == "Raven Message":
			return self.refs
		if doctype == "Raven Channel":
			return [Doc(name="private")]
		return []

	def test_default_off_even_site_flag(self):
		frappe.local.conf = {"trisshul_intake_privacy_enabled": True}
		self.assertFalse(p.release_ready())
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "fresh"]))

	def test_messenger_only_explicit_project_member(self):
		self.enable()
		self.assertFalse(frappe.has_permission("Project", user="staff"))
		self.assertTrue(p.additional_message_access(self.docs["Raven Message", "fresh"]))

	def test_company_wide_access_not_project_involvement(self):
		self.enable()
		self.project_users.clear()
		self.base_permission = True
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "fresh"]))

	def test_project_member_also_needs_private_channel_membership(self):
		self.enable()
		self.members.remove("staff")
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "fresh"]))

	def test_conflicting_company_scope_denies(self):
		self.enable()
		self.scopes = ["OTHER"]
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "fresh"]))

	def test_window_exact_boundary_future_and_invalid(self):
		self.assertTrue(p.within_staff_window(NOW - timedelta(hours=24, microseconds=-1), NOW))
		for value in (NOW - timedelta(hours=24), NOW + timedelta(seconds=1), "bad", None):
			self.assertFalse(p.within_staff_window(value, NOW))

	def test_admin_history_still_needs_scope_and_membership(self):
		self.assertTrue(p.additional_message_access(self.docs["Raven Message", "old"], "manager"))
		self.members.remove("manager")
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "old"], "manager"))

	def test_admin_conflicting_company_scope_denies(self):
		self.scopes = ["OTHER"]
		self.assertFalse(p.additional_message_access(self.docs["Raven Message", "old"], "manager"))

	def test_ordinary_channel_unchanged(self):
		self.assertTrue(p.additional_message_access(Doc(channel_id="ordinary")))

	def test_direct_read_preserves_base_permission(self):
		self.enable()
		self.base_permission = False
		with self.assertRaises(Denied):
			p.require_message_access("fresh")

	def test_name_rows_and_nested_reply_expiry(self):
		self.enable()
		self.assertEqual(p.filter_message_rows(["old", "fresh"]), ["fresh"])
		self.docs["Raven Message", "fresh"].linked_message = "old"
		self.assertIsNone(
			p.filter_message_rows([Doc(name="fresh", replied_message_details="sensitive")])[
				0
			].replied_message_details
		)

	def test_file_owner_is_not_exception_and_thumbnail_reuse_denies(self):
		self.enable()
		self.refs = [self.docs["Raven Message", "old"]]
		file = Doc(owner="staff", file_url="/private/files/photo.jpg")
		self.assertIs(p.private_file_permission(file, "staff", "read"), False)
		self.assertIsNone(p.private_file_permission(file, "manager", "read"))

	def test_file_public_or_url_mutation_rejected(self):
		self.refs = [self.docs["Raven Message", "fresh"]]
		for file in (
			Doc(file_url="x", is_private=0),
			Doc(file_url=None, is_private=1, _old=Doc(file_url="old")),
			Doc(file_url="changed", is_private=1, _old=Doc(file_url="old")),
		):
			with self.assertRaises(Denied):
				p.validate_file(file)

	def test_realtime_user_scoped_not_room_and_excludes_expired_staff(self):
		self.enable()
		p.publish_tagged_message(self.docs["Raven Message", "old"])
		self.assertEqual(len(self.events), 1)
		self.assertEqual(self.events[0][1]["user"], "manager")
		self.assertNotIn("room", self.events[0][1])
		self.assertTrue(self.events[0][1]["after_commit"])

	def test_realtime_foreign_project_staff_no_event(self):
		self.enable()
		self.project_users.clear()
		p.publish_tagged_message(self.docs["Raven Message", "fresh"])
		self.assertEqual([e[1]["user"] for e in self.events], ["manager"])

	def test_channel_activation_manager_only_and_gate(self):
		doc = self.docs["Raven Channel", "private"]
		with self.assertRaises(Denied):
			p.validate_channel(doc)
		frappe.session.user = "manager"
		with self.assertRaisesRegex(Denied, "not enabled"):
			p.validate_channel(doc)

	def test_project_assignment_manager_only(self):
		doc = Doc(name="PROJ-TEST", users=[Doc(user="staff")], _old=Doc(users=[]))
		with self.assertRaises(Denied):
			p.validate_project_members(doc)
		frappe.session.user = "manager"
		p.validate_project_members(doc)

	def test_original_time_and_channel_cannot_be_reset(self):
		self.enable()
		old = self.docs["Raven Message", "fresh"]
		for values in (
			dict(trisshul_original_creation=NOW + timedelta(seconds=1)),
			dict(channel_id="ordinary"),
		):
			doc = Doc(old)
			doc.update(values)
			doc["_old"] = old
			with self.assertRaises(Denied):
				p.validate_message(doc)

	def test_protected_attachment_cannot_use_public_url_or_unverified_blob(self):
		for field in ("file", "file_thumbnail"):
			doc = self.message("new")
			doc[field] = "/files/public-photo.jpg"
			with self.assertRaises(Denied):
				p.validate_message(doc)
		doc = self.message("new")
		native_get_all = frappe.get_all
		frappe.get_all = (
			lambda doctype, **kwargs: [] if doctype == "File" else native_get_all(doctype, **kwargs)
		)
		with self.assertRaises(Denied):
			p.validate_message(doc)

	def test_server_seals_supplied_timestamp(self):
		self.enable()
		doc = self.message("new", NOW - timedelta(days=9))
		p.seal_message(doc)
		self.assertEqual(doc.trisshul_original_creation, NOW)

	def test_no_history_deletion(self):
		with self.assertRaises(Denied):
			p.preserve_message(self.docs["Raven Message", "fresh"])
		with self.assertRaises(Denied):
			p.preserve_channel(self.docs["Raven Channel", "private"])

	def test_source_integrations_parse_and_keep_base_permission(self):
		for name in (
			"raven/intake_privacy.py",
			"raven/hooks.py",
			"raven/permissions.py",
			"raven/api/chat_stream.py",
			"raven/api/raven_message.py",
			"raven/api/search.py",
			"raven/api/mentions.py",
			"raven/api/reactions.py",
			"raven/api/notifications.py",
		):
			ast.parse((ROOT / name).read_text(encoding="utf-8"))
		permissions = (ROOT / "raven/permissions.py").read_text()
		expected = ast.parse(
			"channel_has_permission(channel_doc, user, ptype) and intake_privacy.additional_message_access(doc, user)",
			mode="eval",
		).body
		function = next(
			node
			for node in ast.parse(permissions).body
			if isinstance(node, ast.FunctionDef) and node.name == "message_has_permission"
		)
		self.assertTrue(
			any(
				isinstance(node, ast.Return)
				and node.value is not None
				and ast.dump(node.value) == ast.dump(expected)
				for node in ast.walk(function)
			)
		)
		self.assertIn("owner = {frappe.db.escape(user)}) AND", permissions)

	def test_private_media_no_store_route_and_gate(self):
		source = (ROOT / "apps/web/src/sw.js").read_text(encoding="utf-8")
		self.assertIn("fetchPrivateMedia(request)", source)
		self.assertNotIn("const MEDIA_CACHE", source)
		self.assertIn("purgeLegacyPrivateMediaCache(caches", source)
		self.assertFalse(p.release_ready())

	def test_notification_id_is_message_not_mention_name(self):
		self.enable()
		rows = [Doc(name="mention-a", message_id="old"), Doc(name="mention-b", message_id="fresh")]
		safe = p.filter_notification_rows(rows)
		self.assertEqual([row.name for row in safe], ["mention-b"])
		self.assertEqual(safe[0].trisshul_visibility["source"], "fresh")

	def test_server_row_envelope_uses_actual_viewer_and_original_remaining_time(self):
		self.enable()
		self.docs["Raven Message", "fresh"].trisshul_original_creation = NOW - timedelta(hours=23)
		row = p.filter_message_rows([Doc(name="fresh")])[0]
		scope = row.trisshul_visibility
		self.assertEqual(scope["viewer"], "staff")
		self.assertEqual(scope["source"], "fresh")
		self.assertEqual(scope["remaining_ms"], 3600000)
		self.assertEqual(scope["expires_at_ms"] - scope["issued_at_ms"], 3600000)

	def test_reply_quote_has_its_own_earlier_visibility_envelope(self):
		self.enable()
		self.docs["Raven Message", "parent"] = self.message("parent", NOW - timedelta(hours=23))
		self.docs["Raven Message", "fresh"].linked_message = "parent"
		row = p.filter_message_rows([Doc(name="fresh", replied_message_details='{"content":"quote"}')])[
			0
		]
		quote = __import__("json").loads(row.replied_message_details)
		self.assertEqual(quote["trisshul_visibility"]["source"], "parent")
		self.assertEqual(quote["trisshul_visibility"]["remaining_ms"], 3600000)

	def test_admin_archive_envelope_still_viewer_bound_and_not_staff_expiry(self):
		row = p.filter_message_rows([Doc(name="old")], "manager")[0]
		scope = row.trisshul_visibility
		self.assertEqual(scope["viewer"], "manager")
		self.assertEqual(scope["mode"], "archive")
		self.assertIsNone(scope["remaining_ms"])

	def test_channel_list_applies_project_scope_and_omits_protected_preview(self):
		self.enable()
		rows = [
			Doc(name="private", last_message_details="sensitive", last_message_timestamp=NOW),
			Doc(name="ordinary", last_message_details="retain"),
		]
		safe = p.filter_channel_rows(rows)
		self.assertIsNone(safe[0].last_message_details)
		self.assertEqual(safe[1].last_message_details, "retain")
		self.project_users.clear()
		self.assertEqual([r.name for r in p.filter_channel_rows(rows)], ["ordinary"])

	def test_related_activity_denies_tagged_reaction_or_reminder(self):
		for doc in (Doc(message="fresh"), Doc(message_id="fresh")):
			with self.assertRaises(Denied):
				p.validate_related_activity(doc)

	def test_tagged_mentions_do_not_create_child_rows_or_send_ping(self):
		tree = ast.parse(
			(ROOT / "raven/raven_messaging/doctype/raven_message/raven_message.py").read_text(
				encoding="utf-8"
			)
		)
		method = next(
			n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "extract_mentions"
		)
		namespace = {"intake_privacy": p}
		exec(compile(ast.Module(body=[method], type_ignores=[]), "extract_mentions", "exec"), namespace)
		message = Doc(channel_id="private", mentions=[Doc(user="outsider")])
		namespace["extract_mentions"](message, object())
		self.assertEqual(message.mentions, [])
		self.assertEqual(self.events, [])

	def test_native_private_response_owner_shortcut_gets_additional_denial(self):
		self.enable()
		self.refs = [self.docs["Raven Message", "old"]]

		class Response:
			def __init__(self):
				self.headers = {
					"X-Accel-Redirect": "/protected/private/files/x",
					"ETag": "old",
					"Content-Range": "bytes 0-2/3",
				}
				self.data = b"secret"
				self.status_code = 206
				self.closed = False

			def close(self):
				self.closed = True

			def set_data(self, data):
				self.data = data

		response = Response()
		p.protect_private_file_response(response, Doc(path="/private/files/photo.jpg"))
		self.assertEqual(response.status_code, 403)
		self.assertEqual(response.data, b"")
		self.assertTrue(response.closed)
		self.assertNotIn("X-Accel-Redirect", response.headers)
		self.assertNotIn("Content-Range", response.headers)
		self.assertIn("no-store", response.headers["Cache-Control"])

	def test_private_response_authorization_error_fails_closed(self):
		class Response:
			headers = {}
			status_code = 200

			def close(self):
				pass

			def set_data(self, data):
				self.data = data

		response = Response()
		with patch.object(p, "private_file_permission", side_effect=RuntimeError("db unavailable")):
			p.protect_private_file_response(response, Doc(path="/private/files/photo.jpg"))
		self.assertEqual(response.status_code, 403)
		self.assertEqual(response.data, b"")

	def test_after_request_keeps_native_cors_and_single_registration(self):
		tree = ast.parse((ROOT / "raven/hooks.py").read_text(encoding="utf-8"))
		assignments = [
			node
			for node in tree.body
			if isinstance(node, ast.Assign)
			and any(isinstance(t, ast.Name) and t.id == "after_request" for t in node.targets)
		]
		self.assertEqual(len(assignments), 1)
		self.assertEqual(
			ast.literal_eval(assignments[0].value),
			["raven.api.native.add_cors_headers", "raven.intake_privacy.protect_private_file_response"],
		)

	def test_ordinary_public_response_is_untouched(self):
		response = Doc(headers={}, status_code=200)
		p.protect_private_file_response(response, Doc(path="/files/avatar.jpg"))
		self.assertEqual(response.headers, {})


if __name__ == "__main__":
	unittest.main(verbosity=2)
