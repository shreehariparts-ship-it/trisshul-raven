"""Default-off project-intake privacy candidate.

This module ADDS restrictions to Raven's permissions. It never grants base access.
Activation remains code-gated until the documented read/cache/fanout matrix is accepted.
No records are deleted and no paid model or Telegram route is invoked here.
"""

import json
import time
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

# Deliberately false: routes/cache/device acceptance is not a config-toggle assumption.
INTEGRATION_ACCEPTED = False
POLICY_FIELDS = ("trisshul_intake_policy", "trisshul_project", "trisshul_category")
MANAGER_ROLES = {"System Manager", "TRISSHUL Company Admin"}
CATEGORIES = {"Delivery", "Purchase", "Expense"}
STAFF_WINDOW = timedelta(hours=24)


def release_ready():
	return INTEGRATION_ACCEPTED and bool(frappe.conf.get("trisshul_intake_privacy_enabled", False))


def schema_ready():
	return frappe.db.has_column("Raven Channel", "trisshul_intake_policy") and frappe.db.has_column(
		"Raven Message", "trisshul_original_creation"
	)


def _actor(user=None):
	return user or frappe.session.user


def is_policy_manager(user=None):
	user = _actor(user)
	return user == "Administrator" or bool(MANAGER_ROLES.intersection(frappe.get_roles(user)))


def channel_policy(channel):
	"""Fresh lookup; a thread inherits its parent's protection, never public fallback."""
	if not schema_ready():
		return None
	doc = frappe.get_doc("Raven Channel", channel) if isinstance(channel, str) else channel
	seen = set()
	thread = False
	for _depth in range(4):
		if doc.name in seen:
			return {"invalid": True}
		seen.add(doc.name)
		if doc.get("trisshul_intake_policy"):
			return {
				"channel": doc.name,
				"project": doc.get("trisshul_project"),
				"category": doc.get("trisshul_category"),
				"invalid": doc.type != "Private" or bool(doc.is_direct_message),
				"thread": thread,
			}
		if not doc.is_thread:
			return None
		thread = True
		parent = frappe.db.get_value("Raven Message", doc.channel_name, "channel_id")
		if not parent:
			return {"invalid": True}
		doc = frappe.get_doc("Raven Channel", parent)
	return {"invalid": True}


def _project_access(policy, user):
	if (
		not policy
		or policy.get("invalid")
		or not policy.get("project")
		or policy.get("category") not in CATEGORIES
	):
		return False
	company = frappe.db.get_value("Project", policy["project"], "company")
	if not company:
		return False
	scopes = frappe.get_all(
		"User Permission",
		filters={"user": user, "allow": "Company", "apply_to_all_doctypes": 1},
		pluck="for_value",
	)
	if scopes and company not in scopes:
		return False
	# Messenger staff must not need ERP business Project/Accounts roles just to chat.
	# Explicit manager-maintained Project.users binds involvement to this company/project.
	if not is_policy_manager(user):
		return bool(
			frappe.db.exists(
				"Project User", {"parent": policy["project"], "parenttype": "Project", "user": user}
			)
		)
	return bool(frappe.has_permission("Project", ptype="read", doc=policy["project"], user=user))


def _member(policy, user):
	from raven.utils import is_channel_member

	return bool(is_channel_member(policy["channel"], user))


def additional_channel_access(channel_id, user=None):
	policy = channel_policy(channel_id)
	if policy is None:
		return True
	user = _actor(user)
	if not _project_access(policy, user) or not _member(policy, user):
		return False
	# Tagged threads are intentionally unavailable until their nested-preview matrix is accepted.
	if policy.get("thread"):
		return False
	return is_policy_manager(user) or release_ready()


def within_staff_window(created, current):
	try:
		created, current = get_datetime(created), get_datetime(current)
		age = current - created
		return timedelta(0) <= age < STAFF_WINDOW
	except (TypeError, ValueError, OverflowError):
		return False


def additional_message_access(message, user=None, current=None):
	"""Additional predicate only. Callers must preserve existing Raven access checks."""
	policy = channel_policy(message.channel_id)
	if policy is None:
		return True
	user = _actor(user)
	if not additional_channel_access(message.channel_id, user):
		return False
	if is_policy_manager(user):
		return True
	if not release_ready():
		return False
	stamp = message.get("trisshul_original_creation") or message.creation
	return bool(stamp and within_staff_window(stamp, current or now_datetime()))


def require_message_access(message_id, user=None):
	message = frappe.get_doc("Raven Message", message_id)
	user = _actor(user)
	if not frappe.has_permission(
		"Raven Message", ptype="read", doc=message, user=user
	) or not additional_message_access(message, user):
		frappe.throw(_("This message is not available to this account."), frappe.PermissionError)
	return message


def filter_message_rows(rows, user=None):
	"""Filter raw streams/search rows, re-reading authoritative message metadata.

	Do not trust caller/index copies of channel, time, or nested reply snapshots.
	"""
	if not schema_ready() or not frappe.db.exists("Raven Channel", {"trisshul_intake_policy": 1}):
		return rows
	visible = []
	for row in rows:
		name = (
			row if isinstance(row, str) else row.get("name") or row.get("message_id") or row.get("doc_id")
		)
		if not name:
			continue
		message = frappe.get_doc("Raven Message", name)
		if not additional_message_access(message, user):
			continue
		if isinstance(row, str):
			visible.append(row)
			continue
		copy = frappe._dict(row.copy())
		visibility = client_visibility(message, user)
		if visibility:
			copy["trisshul_visibility"] = visibility
		if message.linked_message:
			parent = frappe.get_doc("Raven Message", message.linked_message)
			if not additional_message_access(parent, user):
				copy["replied_message_details"] = None
				copy["linked_message"] = None
			elif channel_policy(parent.channel_id) and copy.get("replied_message_details"):
				try:
					details = copy.replied_message_details
					details = json.loads(details) if isinstance(details, str) else dict(details)
					details["trisshul_visibility"] = client_visibility(parent, user)
					copy["replied_message_details"] = json.dumps(details)
				except (TypeError, ValueError):
					copy["replied_message_details"] = None
		visible.append(copy)
	return visible


def client_visibility(message, user=None):
	"""Viewer-bound UI expiry hint, never an authorization token or client grant."""
	if channel_policy(message.channel_id) is None:
		return None
	user = _actor(user)
	current = now_datetime()
	issued = time.time_ns() // 1_000_000
	remaining = max(
		0,
		int(
			(
				(get_datetime(message.get("trisshul_original_creation") or message.creation) + STAFF_WINDOW)
				- current
			).total_seconds()
			* 1000
		),
	)
	archive = is_policy_manager(user)
	return {
		"version": 1,
		"viewer": user,
		"channel": message.channel_id,
		"source": message.name,
		"mode": "archive" if archive else "staff",
		"issued_at_ms": issued,
		"expires_at_ms": None if archive else issued + remaining,
		"remaining_ms": None if archive else remaining,
	}


def filter_channel_rows(rows, user=None):
	"""Keep native list authorization, then suppress protected summary snapshots."""
	if not schema_ready():
		return rows
	visible = []
	for row in rows:
		policy = channel_policy(row.name)
		if policy is None:
			visible.append(row)
		elif additional_channel_access(row.name, user):
			copy = frappe._dict(row.copy())
			copy["trisshul_intake_visibility"] = {
				"version": 1,
				"viewer": _actor(user),
				"mode": "archive" if is_policy_manager(user) else "staff",
			}
			copy["last_message_details"] = None
			copy["last_message_timestamp"] = None
			visible.append(copy)
	return visible


def validate_channel(doc, method=None):
	old = doc.get_doc_before_save()
	changed = any(
		(doc.get(f) or None) != (old.get(f) or None if old else None) for f in POLICY_FIELDS
	)
	if changed and not is_policy_manager():
		frappe.throw(
			_("Only an authorised ERP manager may change project-intake privacy."), frappe.PermissionError
		)
	if old and old.get("trisshul_intake_policy"):
		if any(
			(doc.get(f) or None) != (old.get(f) or None)
			for f in (*POLICY_FIELDS, "type", "workspace", "is_direct_message", "is_thread")
		):
			frappe.throw(
				_("Keep the retained project-intake policy; create a separate channel for a different scope.")
			)
	if not doc.get("trisshul_intake_policy"):
		# Creating a thread from a protected root is not an untagged escape route.
		if doc.is_thread:
			parent = frappe.db.get_value("Raven Message", doc.channel_name, "channel_id")
			if parent and channel_policy(parent):
				frappe.throw(
					_("Project-intake threads remain disabled until their privacy acceptance is complete.")
				)
		return
	if doc.type != "Private" or doc.is_direct_message or doc.is_thread or doc.get("is_ai_thread"):
		frappe.throw(_("Project intake requires a private, non-AI, non-thread channel."))
	if doc.get("trisshul_category") not in CATEGORIES or not doc.get("trisshul_project"):
		frappe.throw(_("Select the exact project and Delivery, Purchase or Expense category."))
	if not frappe.has_permission("Project", ptype="read", doc=doc.trisshul_project, user=_actor()):
		frappe.throw(_("The manager must have access to the selected project."), frappe.PermissionError)
	if not old or not old.get("trisshul_intake_policy"):
		if doc.name and frappe.db.exists("Raven Message", {"channel_id": doc.name}):
			frappe.throw(
				_("Use a new empty private channel; do not reclassify existing conversation history.")
			)
	if not release_ready():
		frappe.throw(
			_(
				"Project-intake privacy is not enabled: server routes, files, realtime and client-cache acceptance are still required."
			)
		)


def validate_member(doc, method=None):
	policy = channel_policy(doc.channel_id)
	if policy is None:
		return
	old = doc.get_doc_before_save()
	authority_change = not old or any(
		doc.get(f) != old.get(f) for f in ("channel_id", "user_id", "is_admin")
	)
	if authority_change and not is_policy_manager():
		frappe.throw(
			_("A project-intake manager must assign channel participants."), frappe.PermissionError
		)
	if authority_change and not _project_access(policy, doc.user_id):
		frappe.throw(_("The participant must have access to this project."), frappe.PermissionError)


def validate_project_members(doc, method=None):
	if not schema_ready() or not frappe.db.exists(
		"Raven Channel", {"trisshul_intake_policy": 1, "trisshul_project": doc.name}
	):
		return
	old = doc.get_doc_before_save()
	previous = sorted(row.user for row in old.get("users", [])) if old else []
	current = sorted(row.user for row in doc.get("users", []))
	if previous != current and not is_policy_manager():
		frappe.throw(
			_("An authorised manager must change project-intake participant assignments."),
			frappe.PermissionError,
		)


def seal_message(doc, method=None):
	policy = channel_policy(doc.channel_id)
	if policy is None:
		return
	if not release_ready() or policy.get("thread"):
		frappe.throw(_("Sending to protected intake channels is not enabled yet."))
	if not additional_channel_access(doc.channel_id):
		frappe.throw(_("This account cannot send to the project intake."), frappe.PermissionError)
	if doc.is_forwarded:
		frappe.throw(
			_("Forwarding protected intake evidence is not enabled; use its original private source.")
		)
	# Always server time. A client-supplied creation or expiry never extends visibility.
	doc.trisshul_original_creation = now_datetime()
	if doc.is_reply and doc.linked_message:
		parent = require_message_access(doc.linked_message)
		if parent.channel_id != doc.channel_id:
			frappe.throw(_("Reply in the original protected intake channel."))


def validate_message(doc, method=None):
	old = doc.get_doc_before_save()
	if channel_policy(doc.channel_id) is None and not (old and channel_policy(old.channel_id)):
		return
	for field in ("file", "file_thumbnail"):
		url = doc.get(field)
		if url:
			if not url.startswith("/private/files/"):
				frappe.throw(_("Protected intake requires a private server attachment URL."))
			files = frappe.get_all(
				"File", filters={"file_url": url}, fields=["is_private"], limit_page_length=101
			)
			if not files or len(files) > 100 or any(not row.is_private for row in files):
				frappe.throw(_("Protected intake attachments must have verified private File records."))
	if old:
		for field in ("channel_id", "creation", "trisshul_original_creation"):
			new_value, old_value = doc.get(field) or None, old.get(field) or None
			if field != "channel_id":
				new_value = get_datetime(new_value) if new_value else None
				old_value = get_datetime(old_value) if old_value else None
			if new_value != old_value:
				frappe.throw(_("Retain the message's original project and visibility time."))
		for field in ("text", "is_reply", "linked_message", "is_forwarded"):
			if (doc.get(field) or None) != (old.get(field) or None):
				frappe.throw(
					_("Retain intake evidence; send a linked correction instead of editing its source.")
				)
		if old.file and old.file != doc.file:
			frappe.throw(_("Retain the original intake attachment."))
		if not additional_message_access(old):
			frappe.throw(_("This message is no longer editable by this account."), frappe.PermissionError)


def preserve_message(doc, method=None):
	if channel_policy(doc.channel_id):
		frappe.throw(_("Retain project-intake history; use a reviewed correction instead of deletion."))


def preserve_channel(doc, method=None):
	if channel_policy(doc):
		frappe.throw(_("Retain project-intake history; archive access does not delete its messages."))


def private_file_permission(doc, user=None, ptype=None):
	"""Explicit denials only, including an owner's reused URL; never bypass File checks."""
	if ptype != "read" or not schema_ready() or not doc.file_url:
		return None
	if not frappe.db.exists("Raven Channel", {"trisshul_intake_policy": 1}):
		return None
	refs = frappe.get_all(
		"Raven Message",
		or_filters={"file": doc.file_url, "file_thumbnail": doc.file_url},
		fields=["name", "channel_id", "creation", "trisshul_original_creation"],
		limit_page_length=101,
	)
	if len(refs) > 100:
		return False
	for message in refs:
		if channel_policy(message.channel_id) and not additional_message_access(message, user):
			return False
	return None


def protect_private_file_response(response, request):
	"""Additional last response boundary for native /private/files downloads.

	The native route still authenticates and authorizes first. Unlike an exception
	from after_request (which Frappe logs and suppresses), denial mutates the actual
	response and removes proxy acceleration headers before it leaves the app.
	Installed framework/proxy ordering must still be accepted before activation.
	"""
	if response is None or not request.path.startswith("/private/files/"):
		return
	response.headers["Cache-Control"] = "private, no-store, max-age=0"
	response.headers["Pragma"] = "no-cache"
	response.headers["Expires"] = "0"
	try:
		denied = private_file_permission(frappe._dict(file_url=request.path), ptype="read") is False
	except Exception:
		# Do not let an authorization/database error release already prepared bytes.
		denied = True
	if denied:
		response.close()
		response.direct_passthrough = False
		response.set_data(b"")
		response.status_code = 403
		for header in (
			"X-Accel-Redirect",
			"X-Sendfile",
			"ETag",
			"Last-Modified",
			"Content-Range",
			"Content-Disposition",
			"Accept-Ranges",
		):
			response.headers.pop(header, None)


def validate_file(doc, method=None):
	if not schema_ready():
		return
	old = doc.get_doc_before_save()
	if not doc.file_url and not (old and old.file_url):
		return
	urls = {doc.file_url, old.file_url if old else doc.file_url}
	for url in urls:
		if not url:
			continue
		refs = frappe.get_all(
			"Raven Message",
			or_filters={"file": url, "file_thumbnail": url},
			fields=["channel_id"],
			limit_page_length=101,
		)
		if len(refs) > 100 or any(channel_policy(r.channel_id) for r in refs):
			if not doc.is_private or (old and old.file_url != doc.file_url):
				frappe.throw(_("Keep the original project-intake file URL private and unchanged."))
	if doc.attached_to_doctype == "Raven Message" and doc.attached_to_name:
		channel = frappe.db.get_value("Raven Message", doc.attached_to_name, "channel_id")
		if channel and channel_policy(channel) and not doc.is_private:
			frappe.throw(_("Project-intake attachments must remain private."))


def preserve_file(doc, method=None):
	if not doc.file_url or not schema_ready():
		return
	if not frappe.db.exists("Raven Channel", {"trisshul_intake_policy": 1}):
		return
	refs = frappe.get_all(
		"Raven Message",
		or_filters={"file": doc.file_url, "file_thumbnail": doc.file_url},
		fields=["channel_id"],
		limit_page_length=101,
	)
	if len(refs) > 100 or any(channel_policy(r.channel_id) for r in refs):
		frappe.throw(_("Retain the original project-intake evidence; do not delete it."))


def deny_unaccepted_tagged_operation(channel_id, operation):
	if channel_policy(channel_id):
		frappe.throw(
			_("Protected intake {0} remains disabled pending privacy acceptance.").format(operation),
			frappe.PermissionError,
		)


def filter_unread_rows(rows, user=None):
	"""Conservative boundary: tagged unread is disabled, not falsely calculated."""
	return [row for row in rows if channel_policy(row.get("name") or row.get("channel_id")) is None]


def filter_notification_rows(rows, user=None):
	"""Notification row names may be Mention IDs, not authoritative Message IDs."""
	if not schema_ready() or not frappe.db.exists("Raven Channel", {"trisshul_intake_policy": 1}):
		return rows
	visible = []
	for row in rows:
		if row.get("message_id"):
			message = frappe.get_doc("Raven Message", row["message_id"])
			if additional_message_access(message, user):
				copy = frappe._dict(row.copy())
				visibility = client_visibility(message, user)
				if visibility:
					copy["trisshul_visibility"] = visibility
				visible.append(copy)
	return visible


def validate_related_activity(doc, method=None):
	"""Tagged reactions/reminders are disabled, including ordinary document insertion."""
	message_id = doc.get("message") or doc.get("message_id")
	if message_id:
		channel = frappe.db.get_value("Raven Message", message_id, "channel_id")
		if channel:
			deny_unaccepted_tagged_operation(channel, "reactions and reminders")


def message_query_condition(user=None):
	"""Additional standard-list SQL. Existing owner/native query is preserved by caller."""
	if not schema_ready():
		return "1=1"
	channels = frappe.get_all("Raven Channel", filters={"trisshul_intake_policy": 1}, fields=["name"])
	if not channels:
		return "1=1"
	tagged = [row.name for row in channels]
	allowed = [name for name in tagged if additional_channel_access(name, user)]
	q = frappe.db.escape
	ordinary = "`tabRaven Message`.channel_id NOT IN (" + ",".join(q(name) for name in tagged) + ")"
	if not allowed:
		return ordinary
	protected = "`tabRaven Message`.channel_id IN (" + ",".join(q(name) for name in allowed) + ")"
	if not is_policy_manager(user):
		stamp = "COALESCE(`tabRaven Message`.trisshul_original_creation, `tabRaven Message`.creation)"
		current = now_datetime()
		protected = (
			"("
			+ protected
			+ " AND "
			+ stamp
			+ " > "
			+ q(current - STAFF_WINDOW)
			+ " AND "
			+ stamp
			+ " <= "
			+ q(current)
			+ ")"
		)
	return "(" + ordinary + " OR " + protected + ")"


def publish_tagged_message(doc):
	"""Never put protected content on channel/site-wide rooms or push topics."""
	for row in frappe.get_all(
		"Raven Channel Member", filters={"channel_id": doc.channel_id}, fields=["user_id"]
	):
		user = row.user_id
		if not frappe.has_permission(
			"Raven Message", ptype="read", doc=doc, user=user
		) or not additional_message_access(doc, user):
			continue
		rows = filter_message_rows([doc.as_dict()], user)
		if rows:
			frappe.publish_realtime(
				"message_edited" if doc.is_edited else "message_created",
				{
					"channel_id": doc.channel_id,
					"sender": doc.owner,
					"message_id": doc.name,
					"message_details": rows[0],
				},
				user=user,
				after_commit=True,
			)
