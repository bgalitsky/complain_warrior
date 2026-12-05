"""Show hosted form inspection beside the selected complaint's portal link."""
import sqlite3

import streamlit as st

from cw_attachment_facts import enrich_values_from_attachments
from cw_auth import COOKIE_NAME, TOKEN_DB, is_local_account
from cw_export import from_native
from cw_extension_bridge import approve_hosted_field_plan
from cw_hosted_portal import (
    PortalInspection, PortalInspectionError, hosted_browser_enabled, hosted_browser_key,
    inspection_url, portal_inspection_target,
)


_ACTIVE = "cw_hosted_portal_inspection"
_LINK = "cw_hosted_portal_link"
_STATUS = {
    "login_required": "This portal requires sign-in. Open it in your browser, sign in, and use the form assistant on the complaint page.",
    "manual_step": "The portal needs a manual step before the form is visible. Continue in your browser.",
    "no_form": "The hosted browser could not see a complaint form on this website.",
}


def clear_hosted_inspection():
    active = st.session_state.pop(_ACTIVE, None)
    if active:
        active[1].cancel()


def consume_hosted_inspection_link(complaints_by_id):
    """Select an authorized case when the form assistant opens its inspection link."""
    form_url = st.query_params.get("cw_inspect")
    if form_url is None:
        return None
    case_id = st.query_params.get("cw_case", "")
    del st.query_params["cw_inspect"]
    if "cw_case" in st.query_params:
        del st.query_params["cw_case"]
    complaint = complaints_by_id.get(case_id)
    target = inspection_url(form_url)
    if not complaint or not target:
        st.warning("Open the complaint in Complaint Warrior, then choose Inspect form with OpenAI.")
        return None
    st.session_state[_LINK] = (complaint.complaint_id, target)
    return complaint


@st.fragment(run_every=2)
def _show_active(inspection, owner, require_login):
    if require_login() != owner:
        inspection.cancel()
        st.stop()
    view = inspection.snapshot
    if view.done:
        st.rerun()
    st.caption(view.message)
    if view.approval_id and st.button("Allow this website", key=f"cw_hosted_allow_{view.approval_id}"):
        inspection.approve(view.approval_id)
    if st.button("Cancel inspection", key="cw_hosted_cancel"):
        inspection.cancel()
        st.caption("Closing the hosted browser…")
    if view.screenshot:
        st.image(view.screenshot, caption="Latest hosted browser screenshot")


def _show_result(view, complaint, owner, source_path, portal_url, require_login):
    if view.error:
        st.warning(view.message)
    elif not view.guide:
        st.info(view.message)
    if not view.cleanup_confirmed:
        st.warning("OpenAI has yet to confirm that the hosted browser closed.")

    guide = view.guide
    if not guide:
        return
    if guide["status"] in _STATUS:
        st.info(_STATUS[guide["status"]])
        return
    st.text(guide["form_url"])
    if view.screenshot:
        st.image(view.screenshot, caption="Form observed in the hosted browser")
    raw = complaint.to_json()
    values = enrich_values_from_attachments(raw, from_native(raw, "" if is_local_account(owner) else owner))
    rows = [
        {"Portal field": field["label"], "Case field": field["key"].replace(".", " ").replace("_", " ").capitalize(),
         "Case value": values.get(field["key"]) or "Enter manually"}
        for field in guide["fields"]
    ]
    if not rows:
        st.info("The hosted browser found a form with no unambiguous field matches.")
        return
    st.dataframe(rows, hide_index=True)
    available = [field for field in guide["fields"] if values.get(field["key"])]
    if available:
        choice = st.selectbox("Field to copy", range(len(available)), index=None,
                              format_func=lambda index: available[index]["label"])
        if choice is not None:
            st.code(values[available[choice]["key"]], language=None)
        if st.button("Use these matches for autofill", key="cw_hosted_publish"):
            if require_login() != owner:
                st.stop()
            try:
                approve_hosted_field_plan(
                    st.context.cookies.get(COOKIE_NAME), complaint.complaint_id,
                    source_path, portal_url, {**guide, "fields": available}, TOKEN_DB,
                )
                st.success("Return to the inspected form and click CW within 15 minutes.")
            except (PermissionError, LookupError) as exc:
                st.warning(str(exc))
            except (OSError, sqlite3.Error, ValueError):
                st.error("Could not prepare the matches for browser autofill.")


def render_hosted_inspection(complaint, portal_url, owner, source_path, require_login):
    link = st.session_state.get(_LINK)
    current_url = link[1] if link and link[0] == complaint.complaint_id else ""
    target = portal_inspection_target(portal_url, current_url)
    identity = (owner, complaint.complaint_id, portal_url, target)
    active = st.session_state.get(_ACTIVE)
    if active and active[0] != identity:
        clear_hosted_inspection()
        active = None
    disabled_reason = ""
    if not hosted_browser_enabled():
        disabled_reason = "Cloud browsing is disabled. Set CW_HOSTED_PORTAL_ENABLED=1 in the Streamlit service environment and restart Streamlit."
    elif not hosted_browser_key():
        disabled_reason = "Cloud browsing needs an OpenAI project key. Set CW_HOSTED_PORTAL_API_KEY in the Streamlit service environment."
    elif not target:
        disabled_reason = "Save a public HTTPS company portal for this complaint to start cloud browsing."
    if disabled_reason:
        clear_hosted_inspection()
        active = None
    with st.expander("Inspect form with OpenAI", expanded=bool(active or current_url)):
        if disabled_reason:
            st.info(disabled_reason)
            return
        if current_url and target != current_url:
            st.info("The current tab is on another website. The cloud browser will use the saved company portal.")
        st.caption("OpenAI receives the public portal address and a list of supported fields. Case values are matched here in Complaint Warrior.")
        st.text(target)
        if active and not active[1].snapshot.done:
            _show_active(active[1], owner, require_login)
        else:
            if active:
                _show_result(active[1].snapshot, complaint, owner, source_path, portal_url, require_login)
                st.link_button("Open portal in my browser", target)
            if st.button("Inspect again" if active else "Start hosted inspection", key="cw_hosted_start"):
                if require_login() != owner:
                    st.stop()
                try:
                    inspection = PortalInspection(target)
                    inspection.start()
                    st.session_state[_ACTIVE] = (identity, inspection)
                    st.rerun()
                except PortalInspectionError as exc:
                    st.warning(str(exc))
