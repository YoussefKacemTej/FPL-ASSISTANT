"""Watchlist: players you're tracking, with alerts for what changed since you added them."""

from __future__ import annotations

import json

import streamlit as st

from appkit import pages
from appkit import settings as app_settings
from appkit.context import get_context
from appkit.store import watch_store
from appkit.team import player_label
from fpl import watch
from ui import components as ui

SEVERITY_ICON = {"bad": ":material/arrow_downward:", "good": ":material/arrow_upward:", "info": ":material/info:"}


def render() -> None:
    ctx = get_context()
    p = ctx.players
    ui.page_header("Watchlist", "Track players and see what changed since you started watching", ctx.gw)
    ids = app_settings.watchlist()
    store = watch_store()

    with st.container(border=True):
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        options = [i for i in p.sort_values("pred_next5", ascending=False)["id"].tolist() if i not in ids]
        add = a.multiselect("Add players", options, format_func=lambda i: player_label(p, i), key="watch_add")
        if b.button("Add", icon=":material/add:", width="stretch", disabled=not add):
            for pid in add:
                app_settings.toggle_watch(int(pid))
            st.session_state.pop("watch_add", None)
            st.rerun()

    if not ids:
        ui.empty_state(
            "👁",
            "Nothing on your watchlist",
            "Add players above or with the Watch button in the Explorer. "
            "We'll flag price changes, injuries and fixture swings.",
        )
        return

    baselines = store.ensure(p, ids)
    by_id = p.set_index("id", drop=False)
    cb = app_settings.colour_blind_fdr()
    alerts_total = 0
    for pid in ids:
        if pid not in by_id.index:
            continue
        r = by_id.loc[pid]
        alerts = watch.changes(baselines.get(pid, {}), r)
        alerts_total += len(alerts)
        with st.container(border=True):
            left, mid, right = st.columns([2.2, 3, 1], vertical_alignment="center")
            left.html(ui.player_card(r, r["pred_next5"], "xP5", colour_blind=cb))
            with mid:
                since = str(baselines.get(pid, {}).get("since", ""))[:10]
                if alerts:
                    for sev, text in alerts:
                        st.markdown(f"{SEVERITY_ICON[sev]} {text}")
                else:
                    st.caption(f"No changes since {since}.")
                st.caption(r["why"] or "")
            with right:
                if st.button("Remove", key=f"rm_{pid}", icon=":material/close:", width="stretch"):
                    app_settings.toggle_watch(pid)
                    store.remove(pid)
                    st.rerun()
                if alerts and st.button("Mark seen", key=f"seen_{pid}", icon=":material/done_all:", width="stretch"):
                    store.reset(p, pid)
                    st.rerun()
                if st.button("Compare", key=f"cmp_{pid}", icon=":material/compare_arrows:", width="stretch"):
                    app_settings.add_to_compare(pid)
                    st.switch_page(pages.page("compare"))
    st.caption(f"{alerts_total} change(s) across {len(ids)} players. The list is in the page URL, so bookmark it.")

    c1, c2 = st.columns(2)
    c1.download_button(
        "Export watchlist (JSON)",
        json.dumps({"watch": ids}),
        "fpl_watchlist.json",
        "application/json",
        icon=":material/download:",
    )
    up = c2.file_uploader("Import watchlist JSON", type="json", key="watch_import")
    if up is not None and st.session_state.get("watch_import_done") != up.file_id:
        try:
            new = [int(x) for x in json.loads(up.getvalue())["watch"]]
            st.session_state["watchlist"] = sorted(set(ids) | set(new), key=(ids + new).index)
            st.session_state["watch_import_done"] = up.file_id
            st.rerun()
        except (ValueError, KeyError, TypeError) as exc:
            st.error(f"Not a watchlist export: {exc}")
