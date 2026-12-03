"""ReviewWise product library, investigation and human evidence review.""" 

import json
from html import escape
from pathlib import Path
from hashlib import sha256
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import streamlit as st


API_URL = os.environ.get("REVIEWWISE_API_URL", "http://127.0.0.1:8000").rstrip("/")
PRODUCTS_PER_PAGE = 25
REVIEWS_PER_PAGE = 10
WORKSPACE_PAGES = ("Product Library", "Investigation", "Evidence Review", "Investigation History", "My Tasks")


def get_json(path, **params):
    """Load a scoped resource or stop the current render with a recoverable error."""
    query = f"?{urlencode(params)}" if params else ""
    try:
        with urlopen(f"{API_URL}{path}{query}", timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        st.error(f"The product library request failed (HTTP {error.code}). "
                 "Refresh to retry, or select another dataset, batch, or product.")
    except (URLError, OSError, ValueError):
        st.error("Could not read the product library. Check that the ReviewWise API "
                 "is running and that REVIEWWISE_API_URL points to it, then refresh.")
    st.stop()


def select_record(label, records, id_field, format_record, *, key):
    records_by_id = {record[id_field]: record for record in records}
    return st.selectbox(
        label,
        options=list(records_by_id),
        format_func=lambda record_id: format_record(records_by_id[record_id]),
        key=key,
    )


def page_offset(label, total, page_size, *, key):
    page_count = (total + page_size - 1) // page_size
    if page_count <= 1:
        return 0
    page = st.selectbox(label, range(1, page_count + 1), key=key)
    return (page - 1) * page_size


def show_review(review):
    """Readable source card; source content is escaped or rendered as plain text."""
    with st.container(border=True):
        title = escape(review["review_title"] or "Untitled review")
        st.markdown(f'<div class="rw-review-title">{title}</div>', unsafe_allow_html=True)
        rating = f'{review["rating"]:g} / 5 stars' if review["rating"] is not None else "Rating not provided"
        verified = bool(review["verified_purchase"])
        purchase = "Verified purchase" if verified else "Purchase not verified"
        st.markdown('<div class="rw-review-meta">'
                    f'<span class="rw-pill rating">{escape(rating)}</span>'
                    f'<span class="rw-pill {"verified" if verified else ""}">{purchase}</span>'
                    f'<span class="rw-pill">{escape(str(review["helpful_vote"]))} helpful votes</span>'
                    '</div>', unsafe_allow_html=True)
        st.text(review["review_text"])
        st.caption(f'Source review ID: {review["review_id"]}')


def apply_visual_theme():
    stylesheet = Path(__file__).resolve().parent / "assets" / "styles.css"
    st.markdown("<style>" + stylesheet.read_text(encoding="utf-8") + "</style>", unsafe_allow_html=True)


def show_brand():
    st.markdown('<div class="rw-brand"><div class="rw-logo">'
                '<svg width="27" height="27" viewBox="0 0 28 28" fill="none" aria-hidden="true">'
                '<path d="M5 5h18v14H12l-6 5v-5H5V5Z" stroke="#B6ECE5" stroke-width="1.7" stroke-linejoin="round"/>'
                '<path d="m10 12 3 3 6-6" stroke="#72D7C6" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
                '</svg></div><div><div class="rw-brand-name">ReviewWise</div>'
                '</div></div>', unsafe_allow_html=True)


def show_page_header(page):
    descriptions = {
        "Product Library": "Understand the customer experience. Explore original reviews and discover sentiment patterns in your sample.",
        "Investigation": "Turn a product question into traceable evidence. Find source reviews before drawing conclusions.",
        "Evidence Review": "Bring judgment to the evidence. Review source text, refine your answer, and keep every revision traceable.",
        "Investigation History": "Pick up where you left off. Find saved questions, inspect evidence, and resume your investigations.",
        "My Tasks": "Keep the follow-through in focus. Manage approved work, capture progress, and see what happened next.",
    }
    st.markdown('<div class="rw-topline"><span class="rw-breadcrumb">ReviewWise / Workspace / '
                + escape(page) + '</span><span class="rw-environment">LOCAL WORKSPACE</span></div>'
                '<section class="rw-hero"><div><div class="rw-eyebrow">Evidence before action</div><h1>'
                + escape(page) + '</h1><p>' + escape(descriptions[page]) + '</p></div>'
                '<div class="rw-hero-aside"><strong>A clear path forward</strong>'
                '<span>Traceable source reviews</span><span>Human-reviewed decisions</span><span>Progress you can revisit</span>'
                '</div></section>', unsafe_allow_html=True)
    # Native buttons provide keyboard navigation and synchronize with the sidebar.
    with st.container(key="workspace_navigation"):
        columns = st.columns(len(WORKSPACE_PAGES))
        for column, destination in zip(columns, WORKSPACE_PAGES):
            with column:
                st.button(destination, key=f"navigate:{destination}",
                          type="primary" if destination == page else "secondary",
                          use_container_width=True, on_click=navigate_workspace,
                          args=(destination,))


def navigate_workspace(destination):
    """Callbacks run before rendering, including the sidebar's radio widget."""
    st.session_state["workspace_page"] = destination



def show_product_context(product, dataset_name, dataset_id, batch_id):
    st.markdown('<section class="rw-context"><div class="rw-product-icon">'
                '<svg width="23" height="23" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
                '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm0 9 8-4.5M12 12 4 7.5M12 12v9" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>'
                '</svg></div><div><div class="rw-context-label">Selected product</div>'
                f'<div class="rw-context-title">{escape(str(product["display_name"]))}</div>'
                f'<div class="rw-context-meta">{escape(str(dataset_name))} &nbsp;·&nbsp; Product {escape(str(product["parent_asin"]))}</div>'
                '</div></section>', unsafe_allow_html=True)
    with st.expander("Source identifiers"):
        st.caption("The current selection defines the evidence and prediction scope.")
        st.text(f'Dataset: {dataset_id}')
        st.text(f'Batch: {batch_id}')
        st.text(f'Internal product ID: {product["product_pk"]}')


def show_footer():
    st.markdown('<footer class="rw-footer"><span>ReviewWise · Customer review intelligence</span>'
                '<span>Evidence in context. Decisions by people.</span></footer>', unsafe_allow_html=True)


def main():
    st.set_page_config(page_title="ReviewWise", page_icon="📚", layout="wide")
    apply_visual_theme()
    destination = st.session_state.pop("next_page", None)
    if destination:
        st.session_state["workspace_page"] = destination
    jump = st.session_state.pop("scope_jump", None)
    with st.sidebar:
        show_brand()
        st.markdown('<div class="rw-sidebar-note">Explore, investigate, and act with a clear evidence trail.</div>', unsafe_allow_html=True)
        page = st.radio("Workspace", WORKSPACE_PAGES,
                        key="workspace_page",
                        format_func=lambda name: {"Product Library": "◫  Product Library", "Investigation": "⌕  Investigation",
                                                  "Evidence Review": "✓  Evidence Review", "Investigation History": "◷  Investigation History",
                                                  "My Tasks": "☷  My Tasks"}[name])
        st.divider()
    show_page_header(page)
    if page in ("Investigation History", "My Tasks"):
        with st.sidebar:
            st.info("Search all datasets. Open a record to restore its product context.")
        if page == "Investigation History":
            show_history()
        else:
            show_my_tasks()
        show_footer()
        return
    with st.sidebar:
        st.subheader("Product context")
        st.button("Refresh library")
        datasets = get_json("/datasets")["datasets"]
        if not datasets:
            st.info("No datasets available. Import a CSV in Product Library.")
            if page == "Product Library":
                show_csv_import()
            return
        if jump:
            st.session_state["dataset"] = jump[0]
        dataset_id = select_record("Dataset", datasets, "dataset_id", lambda r: r["source_dataset"], key="dataset")
        dataset_path = f'/datasets/{quote(dataset_id, safe="")}'
        batches = get_json(f"{dataset_path}/batches")["batches"]
        if not batches:
            st.info("No batches available.")
            return
        if jump:
            st.session_state[f"batch:{dataset_id}"] = jump[1]
        batch_id = select_record("Batch", batches, "batch_id", lambda r: r["batch_id"], key=f"batch:{dataset_id}")
        scope = f"{dataset_id}:{batch_id}"
        products_path = f"{dataset_path}/products"
        query = {"batch_id": batch_id, "limit": PRODUCTS_PER_PAGE}
        first = get_json(products_path, **query)
        if not first["total_products"]:
            st.info("No products in this batch.")
            return
        offset = page_offset("Product page", first["total_products"], PRODUCTS_PER_PAGE, key=f"product-page:{scope}")
        products = get_json(products_path, **query, offset=offset) if offset else first
        records = products["products"]
        # A history record may refer to a product outside the current product page.
        target = jump[2] if jump else None
        if target is None and st.session_state.get("evidence_report") and page == "Evidence Review":
            report = st.session_state["evidence_report"]
            if (report["dataset_id"], report["batch_id"]) == (dataset_id, batch_id):
                target = report["product_pk"]
        if target and not any(r["product_pk"] == target for r in records):
            records = [get_json(f'{products_path}/{quote(target, safe="")}', batch_id=batch_id)] + records
        product_key = f"product:{scope}:{offset}"
        if jump:
            st.session_state[product_key] = target
        product_pk = select_record("Product", records, "product_pk", lambda r: f'{r["display_name"]} · {r["parent_asin"]}'
                                   if r["product_title"] else r["display_name"], key=product_key)
    selected_scope = (dataset_id, batch_id, product_pk)
    if st.session_state.get("investigation_scope") != selected_scope:
        current = st.session_state.get("evidence_report")
        for key in ("investigation_result", "save_investigation", "submit_review", "task_proposal", "review_edit"):
            st.session_state.pop(key, None)
        if current is None or tuple(current[k] for k in ("dataset_id", "batch_id", "product_pk")) != selected_scope:
            st.session_state.pop("evidence_report", None)
        st.session_state["investigation_scope"] = selected_scope
    chosen = next(r for r in records if r["product_pk"] == product_pk)
    dataset_name = next(r["source_dataset"] for r in datasets if r["dataset_id"] == dataset_id)
    show_product_context(chosen, dataset_name, dataset_id, batch_id)
    if page == "Product Library":
        show_csv_import()
        show_library_reviews(f'{products_path}/{quote(product_pk, safe="")}/reviews', batch_id, selected_scope)
    elif page == "Investigation":
        show_investigation(dataset_id, batch_id, product_pk)
    else:
        show_evidence_review(selected_scope)
    show_footer()


def show_csv_import():
    with st.expander("Import reviews from CSV"):
        st.caption("Required: product_id, review_text. Optional: product_name, review_id, rating, date. Legacy parent_asin/text supported. UTF-8 CSV, up to 8 MB.")
        st.download_button("Download CSV template", "product_id,review_text,product_name,review_id,rating,date\n",
                           file_name="review_import_template.csv", mime="text/csv")
        upload = st.file_uploader("Review CSV", type=["csv"])
        source = st.text_input("Review source name", max_chars=200).strip()
        if upload is None or not source:
            st.session_state.pop("csv_preview", None)
            return
        if upload.size > 8_000_000:
            st.error("CSV exceeds 8 MB.")
            return
        raw = upload.getvalue()
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            st.error("Save the file as UTF-8 CSV and upload it again.")
            return
        payload = {"source": source, "content": content}
        selection = (source, sha256(raw).hexdigest())
        if st.button("Preview CSV"):
            result = review_request("/csv-import/preview", payload)
            st.session_state["csv_preview"] = (selection, result)
        previous, result = st.session_state.get("csv_preview") or (None, None)
        if previous != selection or result is None:
            return
        st.write(f'{result["reviews"]} reviews across {result["products"]} products')
        st.text(f'Source: {source} · Batch: {result["batch_id"]}')
        st.caption(f'Without ratings: {result.get("unrated_reviews", 0)}. Ready to import; no rows have been saved yet.')
        for row in result["examples"]:
            rating = f'{row["rating"]}/5' if row["rating"] is not None else "Rating not provided"
            st.text(f'{row["parent_asin"]} · {rating} · {row["review_text"]}')
        if st.button("Confirm CSV import"):
            committed = review_request("/csv-import/commit", payload | {
                "confirmed_batch_id": result["batch_id"],
            })
            if committed is not None:
                st.session_state.pop("csv_preview", None)
                st.success("Imported. Select the source under Dataset in the sidebar." if committed["created"]
                           else "This batch was already imported.")


def show_library_reviews(reviews_path, batch_id, scope):
    product = get_json(reviews_path.removesuffix("/reviews"), batch_id=batch_id)
    if product.get("catalog_source_url"):
        st.link_button("Catalog title source", product["catalog_source_url"])
    review_query = {"batch_id": batch_id, "limit": REVIEWS_PER_PAGE}
    first_reviews = get_json(reviews_path, **review_query)
    total = first_reviews["total_reviews"]
    show_product_sentiment(reviews_path, batch_id, scope)
    st.subheader("Reviews")
    if not total:
        st.info("This product has no reviews in the selected batch.")
        return
    review_offset = page_offset(
        "Review page", total, REVIEWS_PER_PAGE, key=f"review-page:{scope}",
    )
    review_page = (
        get_json(reviews_path, **review_query, offset=review_offset)
        if review_offset else first_reviews
    )
    if not review_page["reviews"]:
        st.info("There are no reviews on this page. Choose another page.")
        return
    st.caption(f"Showing {review_offset + 1}–{review_offset + len(review_page['reviews'])} of {total} reviews")
    for review in review_page["reviews"]:
        show_review(review)



def show_sentiment_chart(result):
    """A compact chart with explicit colors and readable labels, including zero counts."""
    rows = []
    for label, key in [("Positive", "positive"), ("Negative", "negative")]:
        count = result["counts"][key]
        percent = result["percentages"][key]
        rows.append({"sentiment": label, "count": count, "percent": percent,
                     "label": f"{count:,}  ({percent:.1f}%)"})
    maximum = max(1, *(row["count"] for row in rows))
    # Keep room for labels even when a category represents 100% of the sample.
    spec = {
        "height": 190,
        "padding": {"left": 0, "right": 12, "top": 12, "bottom": 0},
        "title": {"text": "Predicted sentiment distribution", "anchor": "start",
                  "fontSize": 17, "offset": 20},
        "data": {"values": rows},
        "encoding": {
            "y": {"field": "sentiment", "type": "nominal", "sort": ["Positive", "Negative"],
                  "axis": {"title": None, "labelAngle": 0, "labelFontSize": 14,
                           "labelPadding": 12, "ticks": False, "domain": False}},
            "x": {"field": "count", "type": "quantitative",
                  "scale": {"domain": [0, maximum * 1.5], "nice": False},
                  "axis": {"title": "Number of reviews", "format": ",.0f", "tickMinStep": 1,
                           "tickCount": 4, "domain": False, "gridOpacity": 0.15,
                           "labelPadding": 8, "titlePadding": 12}},
        },
        "layer": [
            {"mark": {"type": "bar", "height": 32, "cornerRadiusEnd": 6},
             "encoding": {
                 "color": {"field": "sentiment", "type": "nominal", "legend": None,
                           "scale": {"domain": ["Positive", "Negative"],
                                     "range": ["#16A34A", "#DC2626"]}},
                 "tooltip": [{"field": "sentiment", "title": "Prediction"},
                             {"field": "count", "title": "Reviews", "format": ",.0f"},
                             {"field": "percent", "title": "Share (%)", "format": ".2f"}]}},
            {"mark": {"type": "text", "align": "left", "baseline": "middle",
                      "dx": 8, "fontSize": 14, "fontWeight": "bold"},
             "encoding": {"text": {"field": "label", "type": "nominal"}}},
        ],
        "background": "transparent",
        "config": {"view": {"stroke": None},
                   "axis": {"labelColor": "#60738A", "titleColor": "#60738A", "gridColor": "#DCE6EE"},
                   "title": {"color": "#223E55"}, "text": {"color": "#223E55"}},
    }
    st.vega_lite_chart(spec=spec, use_container_width=True)
    st.caption("Green = Positive · Red = Negative. Labels show count and share of analyzed reviews.")


def show_product_sentiment(reviews_path, batch_id, scope):
    st.subheader("Product sentiment dashboard")
    st.caption("Local saved MLP predictions for this product in the selected batch. "
               "These are model predictions, separate from customer star ratings. "
               "No Gemini API is required.")
    if st.session_state.get("sentiment_scope") != scope:
        st.session_state.pop("product_sentiment", None)
        st.session_state["sentiment_scope"] = scope
    if st.button("Analyze product sentiment", type="primary"):
        path = reviews_path.removesuffix("/reviews") + "/sentiment?" + urlencode({"batch_id": batch_id})
        request = Request(API_URL + path, data=b"{}", headers={"Content-Type": "application/json"})
        try:
            with st.spinner("Analyzing all reviews in this product/batch…"):
                with urlopen(request, timeout=180) as response:
                    result = json.load(response)
            st.session_state["product_sentiment"] = result
        except (HTTPError, URLError, OSError, ValueError):
            st.session_state.pop("product_sentiment", None)
            st.error("Product sentiment analysis failed. Check backend/model readiness and retry. "
                     "The original reviews are still available below.")
    result = st.session_state.get("product_sentiment")
    if not result:
        return
    cols = st.columns(4)
    for col, label, value in zip(cols, ["Total reviews", "Analyzed", "🟢 Positive", "🔴 Negative"],
                                [result["total_reviews"], result["analyzed_reviews"],
                                 result["counts"]["positive"], result["counts"]["negative"]]):
        col.metric(label, value)
    st.caption(f'Positive: {result["percentages"]["positive"]:.2f}% · '
               f'Negative: {result["percentages"]["negative"]:.2f}%. '
               'Percentages use successfully analyzed reviews only. '
               f'Failed: {result["failed_reviews"]}.')
    if result["failed_reviews"]:
        st.warning(f'{result["failed_reviews"]} reviews could not be analyzed and are excluded from percentages.')
    if result["analyzed_reviews"]:
        show_sentiment_chart(result)
    else:
        st.info("No valid predictions to display.")
    with st.expander("Analysis details"):
        st.text(f'Model: {", ".join(result["model_versions"]) or "No valid predictions"}')
        st.text(f'Elapsed: {result["elapsed_seconds"]} seconds')
        st.text(f'Generated (UTC): {result["generated_at"]}')
        st.caption("Scope: this product in the selected dataset and batch. "
                   "Predicted sentiment describes this imported sample, not all customers.")
    choice = st.selectbox("Filter predicted reviews", ["All", "Positive", "Negative", "Failed"],
                          key=f"sentiment-filter:{scope}")
    filtered = [r for r in result["reviews"] if choice == "All" or
                (choice == "Failed" and r["prediction_error"]) or
                r["predicted_sentiment"] == choice.lower()]
    st.write(f"{len(filtered)} matching reviews")
    offset = page_offset("Prediction page", len(filtered), REVIEWS_PER_PAGE,
                         key=f"sentiment-page:{scope}:{choice}:{result['generated_at']}")
    for row in filtered[offset:offset + REVIEWS_PER_PAGE]:
        st.caption("Predicted sentiment: " + (row["predicted_sentiment"] or "Failed") +
                   (f' · {row["prediction_error"]}' if row["prediction_error"] else ""))
        show_review(row)


def show_investigation(dataset_id, batch_id, product_pk):
    st.subheader("Question and search options")
    with st.form(key=f"investigation:{dataset_id}:{batch_id}:{product_pk}"):
        question = st.text_input("Question", max_chars=500, placeholder="e.g. pump")
        include_sentiment = st.checkbox("Include sentiment")
        submitted = st.form_submit_button("Run investigation", type="primary")

    if submitted:
        st.session_state.pop("investigation_result", None)
        question = question.strip()
        if not question:
            st.warning("Enter a question to investigate.")
            return
        payload = {
            "dataset_id": dataset_id, "batch_id": batch_id, "product_pk": product_pk,
            "question": question, "limit": 5, "include_sentiment": include_sentiment,
            "allow_retry": True,
        }
        request = Request(
            f"{API_URL}/investigations/scoped-preview",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with st.spinner("Searching reviews…"), urlopen(request, timeout=30) as response:
                st.session_state["investigation_result"] = json.load(response)
                st.session_state["save_investigation"] = {"payload": payload, "key": uuid4().hex}
        except HTTPError as error:
            if error.code == 503 and include_sentiment:
                st.error("Investigation unavailable (HTTP 503). Try again with sentiment disabled.")
            else:
                st.error(f"Investigation failed (HTTP {error.code}). Check the selection and try again.")
        except (URLError, OSError, ValueError):
            st.error("Could not read the investigation result. Check the API and try again.")

    result = st.session_state.get("investigation_result")
    if result is not None:
        show_investigation_result(result)
        save_for_review()


def show_investigation_result(result):
    st.text(f'Question: {result["question"]}')
    stats = result["statistics"]
    columns = st.columns(3)
    columns[0].metric("Searched", stats["searched_reviews"])
    columns[1].metric("Matched", stats["matched_reviews"])
    columns[2].metric("Returned", stats["returned_reviews"])
    st.caption(f'Counts are for the final keyword search in this sample. Retries: {result["retry_count"]}.')
    if result["status"] == "insufficient_evidence":
        st.warning("Insufficient evidence")
    st.write(result["summary"])

    sentiment = result["sentiment"]
    predictions = {item["review_pk"]: item for item in sentiment.get("review_predictions", [])}
    if sentiment["status"] == "completed":
        st.caption("Provisional sentiment predictions cover returned evidence only.")
    elif result["include_sentiment"]:
        st.caption("No sentiment predictions were produced.")

    for item in result["evidence"]:
        with st.container(border=True):
            st.text(f'Source review ID: {item["review_id"]}')
            st.text(item["review_text"])
            prediction = predictions.get(item["review_pk"])
            if prediction is not None:
                st.text(f'Local model prediction: {prediction["sentiment"]}')


def review_request(path, payload=None, key=None):
    """Read or submit a workflow resource with a recoverable error."""
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    if key:
        headers["Idempotency-Key"] = key
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(f"{API_URL}{path}", data=data, headers=headers)
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        try:
            detail = json.load(error).get("detail")
        except (OSError, ValueError):
            detail = None
        st.error(f"Request failed (HTTP {error.code}).")
        if isinstance(detail, str):
            st.text(detail)
    except (URLError, OSError, ValueError):
        st.error("Could not read the API response. Check the backend and retry.")


def open_investigation(investigation_id):
    report = review_request(f'/investigations/{quote(investigation_id, safe="")}/report')
    if report is not None:
        st.session_state["evidence_report"] = report
        st.session_state.pop("review_edit", None)
        st.session_state["scope_jump"] = tuple(report[k] for k in ("dataset_id", "batch_id", "product_pk"))
        st.session_state["next_page"] = "Evidence Review"
        st.rerun()


def save_for_review():
    operation = st.session_state["save_investigation"]
    use_gemini = st.checkbox(
        "Use Gemini for semantic matching",
        help="Sends only the new question and candidate question texts to Google.",
        key=f'gemini-duplicates:{operation["key"]}',
    )
    if "investigation_id" in operation:
        investigation_id = operation["investigation_id"]
        st.success(f"Saved as {investigation_id}.")
        if st.button("Open saved investigation"):
            open_investigation(investigation_id)
        return

    if operation.get("duplicate_mode") != use_gemini:
        operation.pop("duplicate_matches", None)
        operation.pop("gemini_unavailable", None)
    matches = operation.get("duplicate_matches")
    save = False
    if matches is None and st.button("Save for review"):
        payload = operation["payload"]
        query = urlencode({key: payload[key] for key in ("dataset_id", "batch_id", "product_pk", "question")})
        if use_gemini:
            with st.spinner("Comparing investigation questions…"):
                result = review_request("/investigations/duplicates/semantic", payload)
        else:
            result = review_request(f"/investigations/duplicates?{query}&include_related=true")
        if result is None:
            return
        matches = result["items"]
        unavailable = result.get("gemini_status") == "unavailable"
        if unavailable or matches:
            operation["duplicate_mode"] = use_gemini
            operation["duplicate_matches"] = matches
            operation["gemini_unavailable"] = unavailable
        else:
            save = True

    if operation.get("gemini_unavailable"):
        st.warning("Gemini comparison was unavailable. Showing local matches only.")
    if matches == [] and operation.get("duplicate_matches") == []:
        st.info("No local matches found.")
        save = st.button("Save as new investigation")
    if matches:
        st.info("Check these saved questions for the same product and batch before saving.")
        match_labels = {"exact": "Exact match", "possible_duplicate": "Possible duplicate",
                        "related": "Related topic", "gemini_same_intent": "Possible duplicate · Gemini",
                        "gemini_related": "Related topic · Gemini"}
        for item in matches:
            with st.container(border=True):
                st.caption(match_labels[item.get("match_type", "exact")])
                show_investigation_metadata(item)
                if st.button("Open existing investigation", key=f'duplicate:{item["investigation_id"]}'):
                    open_investigation(item["investigation_id"])
        save = st.button("Save as new investigation")
    if save:
        saved = review_request("/investigations", operation["payload"], operation["key"])
        if saved is not None:
            operation["investigation_id"] = saved["investigation_id"]
            open_investigation(saved["investigation_id"])


def show_evidence_review(scope):
    with st.expander("Open a saved investigation by ID"):
        with st.form(key=f"open-review:{scope}"):
            investigation_id = st.text_input("Saved investigation ID", max_chars=100)
            if st.form_submit_button("Open saved report"):
                if investigation_id.strip():
                    open_investigation(investigation_id.strip())
                else:
                    st.warning("Enter a saved investigation ID.")
    report = st.session_state.get("evidence_report")
    if report is None:
        st.info("Save an investigation or open one from Investigation History to begin.")
        return
    iid = report["investigation_id"]
    st.subheader("Investigation question")
    st.text(report["question"])
    st.caption(f'Investigation: {iid}')
    st.session_state.pop("review_edit", None)  # Discard stale editors from older sessions.
    if report["assessment_status"] != "human_reviewed":
        st.subheader("1. Assess evidence")
        submit_evidence_review(report)
        return
    summary, history, approval = st.tabs(["Reviewed report", "Review versions", "Task approval"])
    with summary:
        st.caption(f'Saved review: {report["evidence_review_id"]} · Recorded: {report["reviewed_at"]}')
        if st.button("Reload latest report", key=f"refresh-report:{iid}"):
            latest = review_request(f'/investigations/{quote(iid, safe="")}/report')
            if latest:
                st.session_state["evidence_report"] = latest
                st.session_state.pop("task_proposal", None)
                st.rerun()
        show_review_report(report)
    with history:
        versions = review_request(f'/investigations/{quote(iid, safe="")}/evidence-reviews')
        if versions and versions["items"]:
            items = versions["items"]
            ids = [r["evidence_review_id"] for r in items]
            labels = {r["evidence_review_id"]: f'{"Latest" if r["is_latest"] else "Previous"} · {r["reviewed_at"]} · {r["sufficiency"]} · {r["evidence_review_id"]}' for r in items}
            selected = st.selectbox("Read a saved version", ids, format_func=labels.get, key=f"review-version:{iid}")
            historical = review_request(f'/investigations/{quote(iid, safe="")}/evidence-reviews/{quote(selected, safe="")}')
            if historical:
                st.info("Read-only version. Existing proposals and tasks retain their original review reference.")
                show_review_report(historical)
    with approval:
        st.caption("Task approval uses the saved evidence review. Existing task evidence remains unchanged.")
        show_task_approval(report)


def show_ai_prefill(report):
    investigation_id = report["investigation_id"]
    if not report["evidence"]:
        return
    draft_key = f"ai-summary:{investigation_id}"
    history_key = f"ai-draft-history:{investigation_id}"
    history = st.session_state.setdefault(history_key, {})
    for record in report.get("available_ai_drafts", []):
        history[record["draft_id"]] = record
    st.info("AI assistance is optional. You can fill in every field manually and submit without Gemini.")
    if history and st.button("Load latest saved AI draft", key=f"load-ai:{investigation_id}"):
        latest = max(history.values(), key=lambda r: r["generated_at"])
        st.session_state[draft_key] = latest["draft"]
        st.session_state[f"active-ai-draft:{investigation_id}"] = latest["draft_id"]
    st.caption("Optional: sends the saved question and up to five review excerpts to Google Gemini.")
    if st.button("Generate AI summary", key=f"generate-ai:{investigation_id}"):
        with st.spinner("Drafting a summary…"):
            path = f'/investigations/{quote(investigation_id, safe="")}/ai-summary'
            response = review_request(path, {})
        if response is not None and response.get("ai_summary") is not None:
            st.session_state[draft_key] = response["ai_summary"]
            record = response["ai_draft_record"]
            history[record["draft_id"]] = record
            st.session_state[f"active-ai-draft:{investigation_id}"] = record["draft_id"]
    draft = st.session_state.get(draft_key)
    if draft is None:
        return
    if not draft["findings"]:
        st.info("Gemini found no evidence that answered the question.")
    with st.expander("AI draft", expanded=True):
        for finding in draft["findings"]:
            with st.container(border=True):
                st.text(finding["statement"])
                st.text(f'Source review ID: {finding["review_id"]}')
                st.text(finding["excerpt"])

        for review_id, relevance in draft.get("relevance", {}).items():
            experience = draft.get("experience", {}).get(review_id)
            st.text(f"{review_id}: {relevance}" + (f" · {experience}" if experience else ""))
        if draft.get("sufficiency"):
            st.text(f'Proposed evidence sufficiency: {draft["sufficiency"]}')
            st.text(draft["rationale"])
        if draft.get("final_answer"):
            st.markdown("**Proposed final answer**")
            st.text(draft["final_answer"])

    st.caption("The original AI draft is saved for traceability. It is not a submitted review or task approval. "
               "Prefill is optional and only fills empty fields; existing entries are preserved.")
    if not st.button("Use AI draft to prefill", key=f"ai-prefill:{investigation_id}"):
        return

    evidence = {item["review_id"]: item for item in report["evidence"]}
    filled = 0
    for review_id, relevance in draft.get("relevance", {}).items():
        item = evidence.get(review_id)
        if item:
            widget_key = f'relevance:{investigation_id}:{item["review_pk"]}'
            if st.session_state.get(widget_key) is None:
                st.session_state[widget_key] = relevance
                filled += 1

    for field in ("sufficiency", "rationale"):
        widget_key = f"{field}:{investigation_id}"
        if draft.get(field) and not (st.session_state.get(widget_key) or "").strip():
            st.session_state[widget_key] = draft[field]
            filled += 1

    for review_id, experience in draft.get("experience", {}).items():
        item = evidence.get(review_id)
        if item:
            key = f'{investigation_id}:{item["review_pk"]}'
            if (st.session_state.get(f"relevance:{key}") == "relevant"
                    and st.session_state.get(f"experience:{key}") is None):
                st.session_state[f"experience:{key}"] = experience
                filled += 1

    answer_key = f"answer:{investigation_id}"
    if (draft.get("final_answer") and st.session_state.get(f"sufficiency:{investigation_id}") == "sufficient"
            and not (st.session_state.get(answer_key) or "").strip()):
        st.session_state[answer_key] = draft["final_answer"]
        filled += 1

    for finding in draft["findings"]:
        item = evidence.get(finding["review_id"])
        excerpt = finding["excerpt"]
        if not item or not excerpt or excerpt not in item["review_text"]:
            continue
        key = f'{investigation_id}:{item["review_pk"]}'
        if st.session_state.get(f"relevance:{key}") == "irrelevant":
            continue
        for field, value in (("excerpt", excerpt), ("note", finding["statement"])):
            widget_key = f"{field}:{key}"
            if not st.session_state.get(widget_key, "").strip():
                st.session_state[widget_key] = value
                filled += 1
    if filled:
        used_key = f"ai-prefilled-ids:{investigation_id}"
        used = st.session_state.setdefault(used_key, [])
        active_id = st.session_state.get(f"active-ai-draft:{investigation_id}")
        if active_id and active_id not in used:
            used.append(active_id)
        st.success(f"Filled {filled} empty fields. Check the suggestions against the source reviews.")
    else:
        st.info("No empty fields could be filled from the matching evidence.")


def submit_evidence_review(report):
    investigation_id = report["investigation_id"]
    assessments = []
    show_ai_prefill(report)
    if not report["evidence"]:
        st.info("This investigation returned no source reviews.")
    for index, item in enumerate(report["evidence"], 1):
        review_pk = item["review_pk"]
        key = f"{investigation_id}:{review_pk}"
        with st.container(border=True):
            st.markdown(f"**Evidence {index}**")
            source_column, assessment_column = st.columns([1, 1], gap="large")
            with source_column:
                st.caption("Saved source review · copy exact excerpts from here")
                st.text(f'Source review ID: {item["review_id"]}')
                st.text(item["review_text"])
            with assessment_column:
                relevance = st.selectbox("Relevance", ["relevant", "irrelevant", "uncertain"],
                                     index=None, key=f"relevance:{key}")
                excerpt = st.text_area("Exact source excerpt", max_chars=20000, key=f"excerpt:{key}")
                note = st.text_area("Review note", max_chars=2000, key=f"note:{key}")
                experience = "not_assessed"
                if relevance == "relevant":
                    experience = st.selectbox(
                        "Question-specific experience",
                        ["not_assessed", "favorable", "unfavorable", "mixed", "neutral"],
                        index=None, key=f"experience:{key}",
                    ) or "not_assessed"
        assessments.append({"review_pk": review_pk, "relevance": relevance, "excerpt": excerpt or None,
                            "note": note.strip(), "experience": experience})

    st.subheader("2. Overall assessment")
    sufficiency = st.selectbox("Evidence sufficiency", ["sufficient", "insufficient", "uncertain"],
                               index=None, key=f"sufficiency:{investigation_id}")
    rationale = st.text_area("Overall rationale", max_chars=2000, key=f"rationale:{investigation_id}")
    answer = None
    if sufficiency == "sufficient":
        answer = st.text_area("Final answer", max_chars=4000, key=f"answer:{investigation_id}").strip()
    st.subheader("3. Confirm and save")
    st.warning("Please confirm: once submitted, this evidence review cannot be modified.")
    st.caption("Submitting this review does not approve or create a task.")
    if not st.button("Submit evidence review", type="primary", key=f"submit:{investigation_id}"):
        return
    if not sufficiency or not rationale.strip() or any(not a["relevance"] or not a["note"] for a in assessments):
        st.warning("Select relevance and write a note for each review, then provide sufficiency and a rationale.")
        return
    if sufficiency == "sufficient" and not answer:
        st.warning("Write an answer supported by the reviewed evidence.")
        return
    invalid = [a for a in assessments if a["excerpt"] is not None and
               a["excerpt"] not in next(r["review_text"] for r in report["evidence"] if r["review_pk"] == a["review_pk"])]
    if invalid:
        for a in invalid:
            source = next(r for r in report["evidence"] if r["review_pk"] == a["review_pk"])
            st.error(f'Exact source excerpt does not match saved review {source["review_id"]}. Copy a contiguous passage, including original spaces and punctuation.')
        return
    if any(a["relevance"] == "relevant" and not (a["excerpt"] or "").strip() for a in assessments):
        st.warning("Every relevant review requires an exact source excerpt.")
        return
    history = st.session_state.get(f"ai-draft-history:{investigation_id}", {})
    used = st.session_state.get(f"ai-prefilled-ids:{investigation_id}", [])
    payload = {"assessments": assessments, "sufficiency": sufficiency, "rationale": rationale.strip(), "answer": answer,
               "ai_usage": {"generated_draft_ids": list(history), "prefilled_draft_ids": list(used)}}
    operation = st.session_state.get("submit_review")
    # Keep the same key when retrying an identical submission after a transport failure.
    if operation is None or (operation["id"], operation["payload"]) != (investigation_id, payload):
        operation = {"id": investigation_id, "payload": payload, "key": uuid4().hex}
        st.session_state["submit_review"] = operation
    saved_report = review_request(
        f'/investigations/{quote(investigation_id, safe="")}/evidence-review', payload, operation["key"],
    )
    if saved_report is not None:
        st.session_state["evidence_report"] = saved_report
        st.session_state.pop("review_edit", None)
        st.session_state.pop("task_proposal", None)
        st.rerun()


def show_review_report(report):
    st.subheader("Human-reviewed report")
    if report.get("revision"):
        st.caption(f'Revises: {report["revision"]["revises_evidence_review_id"]}')
        if report["revision"].get("note"):
            st.text(report["revision"]["note"])
    assistance = report.get("ai_assistance")
    if assistance is None:
        st.caption("Legacy report: AI assistance was not tracked; previous usage cannot be determined.")
    else:
        mode = ("AI prefill used; human-confirmed" if assistance["prefill_used"] else
                "AI draft generated; no prefill recorded" if assistance["draft_generated"] else
                "Manual entry; no AI draft recorded for this submission")
        st.info(mode)
        st.caption(f'Human submission recorded at: {report.get("reviewed_at", "Not recorded")}')
        if assistance["drafts"]:
            with st.expander("AI draft source records"):
                for record in assistance["drafts"]:
                    st.text(f'Model: {record["model"]} · Generated: {record["generated_at"]}')
                    st.text(f'Draft ID: {record["draft_id"]}')
                    st.caption("Prefill used" if record["draft_id"] in assistance["prefilled_draft_ids"] else "Generated only; no prefill recorded")
                    st.json(record["draft"])
    
    sufficiency = report["evidence_sufficiency"]
    st.text(f'Evidence sufficiency: {sufficiency["status"]}')
    st.text(sufficiency["rationale"])
    answer = report["answer"]
    cited = set(answer["citation_review_pks"]) if answer else set()
    if answer:
        st.markdown("**Final answer**")
        st.text(answer["text"])
    for item in report["evidence"]:
        assessment = item["human_assessment"]
        with st.container(border=True):
            st.text(f'Source review ID: {item["review_id"]}')
            if item["review_pk"] in cited:
                st.caption("Cited in the reviewer answer")
            st.text(f'{assessment["relevance"]} · {assessment["experience"]}')
            if assessment["excerpt"]:
                st.text(assessment["excerpt"])
            st.text(assessment["note"])
            with st.expander("Original review"):
                st.text(item["review_text"])


def show_task_approval(report):
    st.subheader("Task Suggestion")
    if report["evidence_sufficiency"]["status"] != "sufficient":
        st.info("A sufficient saved evidence review is required to prepare a task proposal.")
        return

    review_id = report["evidence_review_id"]
    investigation_id = report["investigation_id"]
    gate = st.session_state.get("task_proposal")
    if gate and (gate["investigation_id"], gate["evidence_review_id"]) != (investigation_id, review_id):
        gate = None

    if gate is None:
        with st.form(key=f"open-proposal:{review_id}"):
            proposal_id = st.text_input("Existing proposal ID", max_chars=100)
            open_proposal = st.form_submit_button("Open proposal")
        if open_proposal:
            proposal_id = proposal_id.strip()
            if proposal_id:
                loaded = review_request(f'/task-proposals/{quote(proposal_id, safe="")}')
                if loaded and (loaded["investigation_id"], loaded["evidence_review_id"]) == (investigation_id, review_id):
                    gate = loaded
                    st.session_state["task_proposal"] = gate
                elif loaded:
                    st.warning("This proposal belongs to a different investigation or evidence review.")
            else:
                st.warning("Enter an existing proposal ID.")

    if gate is None:
        base_path = f'/investigations/{quote(investigation_id, safe="")}'
        preview = review_request(f"{base_path}/task-suggestion")
        if preview is None:
            return
        if preview["evidence_review_id"] != review_id:
            st.warning("Open the latest saved report before preparing a proposal.")
            return
        if preview["suggestion"] is None:
            st.info(preview["reason"])
            return
        show_task_content(preview["suggestion"])
        if st.button("Save or reopen proposal", key=f"prepare:{review_id}"):
            # The same review can resume a proposal created by this frontend after a refresh.
            saved = review_request(
                f"{base_path}/task-proposals", {"evidence_review_id": review_id}, f"frontend-{review_id}",
            )
            if saved is not None:
                st.session_state["task_proposal"] = saved
                st.rerun()
        return

    st.text(f'Proposal ID: {gate["proposal_id"]}')
    st.text(f'Approval status: {gate["status"]}')
    if gate["status"] == "awaiting_approval":
        show_task_content(gate["suggestion"])
        submit_task_decision(gate)
    elif gate["task"] is not None:
        st.success(f'Task ID: {gate["task"]["task_id"]}')
        show_task_content(gate["task"])
    else:
        st.info("Proposal declined. No task was created.")
        show_task_content(gate["suggestion"])
    if gate["decision"] and gate["decision"]["note"]:
        st.text(gate["decision"]["note"])


def show_task_content(content):
    st.text(content["title"])
    st.text(content["description"])
    with st.expander("Task evidence"):
        for item in content["evidence"]:
            st.text(f'Source review ID: {item["review_id"]} · {item["experience"]}')
            st.text(item["excerpt"])


def submit_task_decision(gate):
    proposal_id = gate["proposal_id"]
    labels = {"accept": "Accept", "edit": "Edit and accept", "decline": "Decline"}
    action = st.radio("Decision", list(labels), index=None, format_func=labels.get,
                      key=f"decision:{proposal_id}")
    if action is None:
        return

    with st.form(key=f"confirm-decision:{proposal_id}:{action}"):
        payload = {"action": action}
        if action == "edit":
            suggestion = gate["suggestion"]
            payload["edited_title"] = st.text_input("Task title", suggestion["title"], max_chars=200).strip()
            payload["edited_description"] = st.text_area(
                "Task description", suggestion["description"], max_chars=4000,
            ).strip()
        note = st.text_area("Decision note (optional)", max_chars=2000).strip()
        submitted = st.form_submit_button(f"Confirm {labels[action].lower()}")
    if not submitted:
        return
    if action == "edit" and (not payload["edited_title"] or not payload["edited_description"]):
        st.warning("Enter both an edited title and description.")
        return

    payload["note"] = note or None
    # Identical retries use the same key, including after reopening the saved proposal.
    fingerprint = sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    path = f'/task-proposals/{quote(proposal_id, safe="")}'
    result = review_request(f"{path}/decision", payload, f"frontend-{fingerprint}")
    if result is None:
        # A competing decision may already have finalized this proposal.
        result = review_request(path)
    if result is not None and result["status"] != "awaiting_approval":
        st.session_state["task_proposal"] = result
        st.rerun()


TASK_STATUS_LABELS = {"open": "To Do", "in_progress": "In Progress", "completed": "Completed"}
NEXT_TASK_STATUS = {"open": "in_progress", "in_progress": "completed"}


def history_page(path, key, query, **filters):
    size = 20
    page = st.number_input("Page", min_value=1, step=1, key=f"page:{key}:{query}:{filters}")
    params = urlencode({"q": query, "limit": size, "offset": (page - 1) * size, **filters})
    result = review_request(f"{path}?{params}")
    if result is None:
        return []
    if not result["items"]:
        st.info("No matching records on this page.")
    if result["has_more"]:
        st.caption("More results are available on the next page.")
    return result["items"]


def show_investigation_metadata(item):
    product = item["parent_asin"]
    if item["product_title"]:
        product = f'{item["product_title"]} · {product}'
    st.text(f'Product: {product}')
    st.text(f'Investigation question: {item["question"]}')
    st.caption(f'{item["source_dataset"]} · {item["batch_id"]}')
    if "task_count" in item:
        review_status = "Reviewed" if item["reviewed"] else "Awaiting review"
        st.caption(f'{item["created_at"]} · {review_status} · '
                   f'{item["unfinished_tasks"]} unfinished / {item["task_count"]} approved tasks')


def show_history():
    st.subheader("Saved investigations")
    query = st.text_input("Search by product, question, or investigation ID", max_chars=500).strip()
    for item in history_page("/investigations", "investigations", query):
        investigation_id = item["investigation_id"]
        with st.container(border=True):
            show_investigation_metadata(item)
            st.text(investigation_id)
            if st.button("Open investigation", key=f"history-open:{investigation_id}"):
                open_investigation(investigation_id)
            if item["task_count"] and st.button("Find linked tasks", key=f"history-tasks:{investigation_id}"):
                st.session_state["task_search_preset"] = investigation_id
                st.session_state["next_page"] = "My Tasks"
                st.rerun()


def show_my_tasks():
    st.subheader("Approved task list")
    preset = st.session_state.pop("task_search_preset", None)
    if preset:
        st.session_state["task_search"] = preset
        st.session_state["task_filter"] = "all"
     
    if st.session_state.pop("show_all_tasks_after_complete", False):
        st.session_state["task_filter"] = "all"
            
    query = st.text_input("Search by product, question, task title, or ID",
                          max_chars=500, key="task_search").strip()
    status = st.selectbox("Task status", ["unfinished", "all", "completed"],
                          format_func={"unfinished": "Unfinished", "all": "All", "completed": "Completed"}.get,
                          key="task_filter")
    for item in history_page("/tasks", "tasks", query, status=status):
        task_id = item["task_id"]
        with st.container(border=True):
            show_investigation_metadata(item)
            st.text(f'{item["title"]} · {TASK_STATUS_LABELS[item["task_status"]]}')
            st.caption(f'Updated: {item["updated_at"]} · {task_id}')
            is_open = st.session_state.get("open_task_id") == task_id

            if st.button("Close task" if is_open else "Open task", key=f"list-task:{task_id}"):
                if is_open:
                    st.session_state.pop("open_task_id", None)
                    st.session_state.pop("task_history", None)
                else:
                    load_task_history(task_id)
                    if st.session_state.get("task_history", {}).get("task", {}).get("task_id") == task_id:
                        st.session_state["open_task_id"] = task_id
                        st.session_state["task_context"] = item

                st.rerun()  # Refresh button label immediately

            if st.session_state.get("open_task_id") == task_id:
                with st.expander("Task details, status updates and history", expanded=True):
                    show_task_details()
    st.caption("You can also open an approved task by its Task ID (T-…).")
    with st.form("open-task"):
        task_id = st.text_input("Task ID", max_chars=100)
        submitted = st.form_submit_button("Open task")

    if submitted:
        task_id = task_id.strip()
        st.session_state.pop("task_history", None)
        if not task_id.startswith("T-"):
            st.warning("Enter the Task ID shown after approval.")
        else:
            load_task_history(task_id)
            show_task_details()


def show_task_details():
    record = st.session_state.get("task_history")
    if record is None:
        return
    task = record["task"]
    task_id = task["task_id"]
    if st.button("Refresh task and history"):
        load_task_history(task_id)
        record = st.session_state["task_history"]
        task = record["task"]

    st.text(f'Task ID: {task_id}')
    st.text(f'Status: {task["status_label"]} · Revision {task["revision"]}')
    st.text(f'Investigation ID: {task["investigation_id"]}')
    context = st.session_state.get("task_context", {})
    if context.get("task_id") == task_id:
        show_investigation_metadata(context)
    if st.button("Open original investigation", key=f"task-investigation:{task_id}"):
        open_investigation(task["investigation_id"])
    show_task_content(task)

    submit_task_update(task)
    st.markdown("**Task history**")
    event_labels = {"created_from_approval": "Created from approval",
                    "status_changed": "Status changed", "note_added": "Note added"}
    for event in record["history"]:
        with st.container(border=True):
            st.text(f'Revision {event["revision"]} · {event_labels[event["event_type"]]}')
            st.caption(event["created_at"])
            before = TASK_STATUS_LABELS.get(event["from_status"])
            after = TASK_STATUS_LABELS[event["to_status"]]
            st.text(f"{before} → {after}" if before else after)
            if event["note"]:
                st.text(event["note"])


def load_task_history(task_id):
    record = review_request(f'/tasks/{quote(task_id, safe="")}/history')
    if record is not None:
        st.session_state["task_history"] = record


def submit_task_update(task):
    task_id = task["task_id"]
    revision = task["revision"]
    next_status = NEXT_TASK_STATUS.get(task["status"])
    with st.form(key=f"task-update:{task_id}:{revision}"):
        change_status = False
        if next_status:
            change_status = st.checkbox(f'Move to {TASK_STATUS_LABELS[next_status]}')
        note = st.text_area("Task note", max_chars=2000).strip()
        submitted = st.form_submit_button("Save task update")

    if not submitted:
        return
    if not change_status and not note:
        st.warning("Choose a status change or enter a task note.")
        return

    payload = {"expected_revision": revision}
    if change_status:
        payload["status"] = next_status
    if note:
        payload["note"] = note
    # The same revision and payload reuse the key after a response is lost.
    fingerprint = sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    result = review_request(f'/tasks/{quote(task_id, safe="")}/updates', payload, f"frontend-{fingerprint}")
    if result is None:
        st.info("If another update changed this task, refresh the task and review its current status before retrying.")
        return

    st.session_state.pop("task_history", None)
    load_task_history(task_id)
    if "task_history" in st.session_state:
        st.rerun()
    st.info("The update was saved. Open the task again to load its latest history.")


if __name__ == "__main__":
    main()
