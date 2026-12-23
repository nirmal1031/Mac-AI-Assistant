"""On-screen view of a report (from medassist.reports.builder): the same data as the PDF."""

import pandas as pd
import streamlit as st

from medassist.auth.roles import ROLES
from medassist.core import safety

REVIEW_SECTIONS = (("Trends", "trends"), ("Needs attention", "concerns"),
                   ("Follow-up to consider", "suggested_follow_up"),
                   ("Rehabilitation and exercise to discuss", "rehabilitation_and_exercise"))


def show_report(report):
    p = report["patient"]
    st.subheader(report["title"])
    st.caption(f"{p['sex']}, {p['age']} years (born {p['birth_date']}) · {report['period']['from']} to "
               f"{report['period']['to']} · prepared by {report['generated_by']} "
               f"({ROLES.get(report['generated_by_role'], report['generated_by_role'])})"
               + (" · synthetic test record" if p["synthetic"] else ""))

    review = report.get("ai_review")
    if review:
        with st.container(border=True):
            st.markdown(f"**AI review** · local model {review.get('model', '')} · decision support only, "
                        "not a diagnosis")
            if claims := safety.check_output(review):
                st.warning(safety.warning_for(claims), icon="⚠️")
            st.write(review["summary"])
            for title, key in REVIEW_SECTIONS:
                if review.get(key):
                    st.markdown(f"**{title}**\n" + "\n".join(f"- {item}" for item in review[key]))

    left, right = st.columns(2)
    active = "\n".join(f"- {c['name']} (since {c['since']})" for c in report["active_conditions"])
    left.markdown("**Active conditions**\n" + (active or "\nNone recorded."))
    if report["follow_ups"]:
        follow_ups = "\n".join(f"- {f['date']}: {f['title']} ({f['author']})" for f in report["follow_ups"])
        right.markdown("**Upcoming follow-ups**\n" + follow_ups)
    if report["resolved_conditions"]:
        right.markdown("**Resolved in the period**\n" + "\n".join(
            f"- {c['name']} ({c['onset']} to {c['resolved']})" for c in report["resolved_conditions"]))

    if report["vitals"]:
        st.markdown("**Measurements**")
        st.dataframe(pd.DataFrame([{"Measurement": v["name"], "Latest": v["latest"], "Unit": v["unit"],
                                    "Date": v["latest_at"], "Change": v["change"] if v["count"] > 1 else None,
                                    "Min": v["min"], "Max": v["max"], "Readings": v["count"]}
                                   for v in report["vitals"]]), hide_index=True, width="stretch")
        charted = [v for v in report["vitals"] if v["count"] > 1][:6]
        columns = st.columns(3)
        for i, v in enumerate(charted):
            with columns[i % 3]:
                st.caption(f"{v['name']} ({v['unit']})" if v["unit"] else v["name"])
                series = pd.DataFrame(v["series"], columns=["Date", v["name"]])
                series["Date"] = pd.to_datetime(series["Date"])
                st.line_chart(series, x="Date", y=v["name"], height=160)

    if report["symptoms"]:
        st.markdown("**Symptom timeline**")
        st.dataframe(pd.DataFrame(report["symptoms"]), hide_index=True, width="stretch")
    if report["visits"]:
        st.markdown(f"**Visits** ({len(report['visits'])})")
        st.dataframe(pd.DataFrame(report["visits"]), hide_index=True, width="stretch", height=220)
    if report["notes"]:
        st.markdown("**Clinical notes**")
        for n in report["notes"]:
            st.markdown(f"_{n['date']} · {n['kind']} · {n['title']}_ — {n['author']}"
                        + (" (amended)" if n["amended"] else ""))
            st.text(n["body"])
    if report["assessments"]:
        st.markdown("**Decision-support assessments**")
        for a in report["assessments"]:
            st.markdown(f"_{a['created_at'][:10]} · {a['created_by']}_: {a['presentation']}")
            for flag in a["rule_flags"] + a["red_flags"]:
                st.error(f"🚨 {flag}")
            if a["summary"]:
                st.write(a["summary"])
            for c in a["conditions"]:
                cites = (" [" + ", ".join(str(n) for n in c["sources"]) + "]") if c["sources"] else ""
                st.markdown(f"- {c['name']} ({c['likelihood']}){cites}")
            for s in a["sources"]:
                st.caption(f"[{s['number']}] [{s['title']}]({s['url']})")
