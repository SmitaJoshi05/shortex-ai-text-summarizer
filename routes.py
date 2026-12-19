from io import BytesIO

from flask import Blueprint, abort, current_app, redirect, render_template, request, send_file, session, url_for

from security import current_user, digest, limiter, login_required
from services.documents import extract_text_from_file
from services.inference import (InferenceResult, InputLimit, InferenceBusy, InferenceBudgetExceeded,
                                InferenceUnavailable, LENGTH_CHOICES, length_cap)
from services.history import RETENTION_CHOICES, delete_summaries, history_page, save_summary, visible_history
from services.presentation import describe_result, text_digest


def create_summary_blueprint(run_model, inference_slot):
    bp = Blueprint("summaries", __name__)

    @bp.get("/")
    def landing():
        return render_template("landing.html")

    @bp.route("/dashboard", methods=["GET", "POST"])
    @login_required
    def dashboard():
        values = request.form if request.method == "POST" else request.args
        search = request.form.get("search", "").strip() if request.method == "POST" else ""
        if len(search) > 100:
            abort(400)
        page = values.get("page", "1")
        if not page.isascii() or not page.isdigit() or len(page) > 6:
            abort(400)
        page = int(page)
        order = values.get("order", "newest")
        if page < 1 or page > 100000 or order not in {"newest", "oldest"}:
            abort(400)
        result = history_page(current_user().id, page, current_app.config["HISTORY_PAGE_SIZE"], order, search)
        if page > 1 and not result.items:
            abort(404)
        return render_template("dashboard.html", pagination=result, summaries=result.items, order=order, search=search)

    @bp.get("/history/<int:summary_id>")
    @login_required
    def summary_detail(summary_id):
        item = visible_history(current_user().id).filter_by(id=summary_id).first_or_404()
        return render_template("summary_detail.html", item=item, digest=text_digest(item.summary))

    @bp.get("/history/<int:summary_id>/download")
    @login_required
    def download_summary(summary_id):
        item = visible_history(current_user().id).filter_by(id=summary_id).first_or_404()
        return send_file(BytesIO(item.summary.encode("utf-8")), mimetype="text/plain",
                         as_attachment=True, download_name=f"shortex-summary-{item.id}.txt",
                         conditional=False, etag=False)

    @bp.post("/delete_summary/<int:summary_id>")
    @login_required
    def delete_summary(summary_id):
        if request.form.get("confirm") != "yes":
            abort(404 if not visible_history(current_user().id).filter_by(id=summary_id).first() else 400)
        if not delete_summaries(current_user().id, summary_id):
            abort(404)
        return redirect(url_for("summaries.dashboard"))

    @bp.post("/delete_history")
    @login_required
    def delete_history():
        if request.form.get("confirm") != "yes":
            abort(400)
        delete_summaries(current_user().id)
        return redirect(url_for("summaries.dashboard"))

    @bp.route("/summarize", methods=["GET", "POST"])
    @limiter.limit("3 per minute; 20 per hour", methods=["POST"])
    def summarize():
        max_tokens = current_app.config["MODEL_MAX_NEW_TOKENS"]
        length_options = {key: (label, length_cap(max_tokens, key)) for key, label in LENGTH_CHOICES.items()}
        if request.method == "GET":
            return render_template("summarizer.html", length_options=length_options, selected_length="medium")
        text = request.form.get("text", "")
        uploaded = request.files.get("file")
        save = request.form.get("save_summary") == "yes"
        retention = request.form.get("retention", "30")
        user = current_user()
        user_id = user.id if user else None
        token_digest = digest(session["auth_token"]) if user else None
        length = request.form.get("length", "medium")
        selected_length = length if length in LENGTH_CHOICES else "medium"

        def render_workspace(**context):
            # Pasted input can be restored after a recoverable error. Never
            # echo an oversized input or reselect a file/opt-in automatically.
            if "original" not in context and len(request.form.get("text", "")) <= current_app.config["MAX_TEXT_CHARS"]:
                context["original"] = request.form.get("text", "")
            return render_template("summarizer.html", length_options=length_options,
                                   selected_length=selected_length, **context)

        if length not in LENGTH_CHOICES:
            return render_workspace(error="Select a valid summary length."), 400
        if not inference_slot.acquire(blocking=False):
            return render_workspace(error="Summarization is busy. Try again shortly."), 503
        try:
            if save and (user is None or retention not in RETENTION_CHOICES):
                raise ValueError("Sign in and select a valid retention period to save a summary.")
            if uploaded and uploaded.filename:
                text = extract_text_from_file(uploaded, current_app.config)
            if not text.strip():
                raise ValueError("Enter text or upload a non-empty document.")
            if len(text) > current_app.config["MAX_TEXT_CHARS"]:
                raise ValueError("Document exceeds the text limit.")
            try:
                result = run_model(text) if length == "medium" else run_model(text, length)
            except InputLimit:
                return render_workspace(error="Document exceeds the model token limit or contains no usable text. Try a shorter document."), 400
            except InferenceBudgetExceeded:
                return render_workspace(error="Document exceeded the inference budget. Try a shorter document."), 503
            except InferenceBusy:
                return render_workspace(error="Summarization is busy. Try again shortly."), 503
            except InferenceUnavailable:
                current_app.logger.warning("Summarization model unavailable")
                return render_workspace(error="Summarization model is temporarily unavailable. Please try again."), 503
            except Exception:
                current_app.logger.warning("Summarization failed")
                return render_workspace(error="Summarization failed. Please try again."), 503
        except ValueError as exc:
            return render_workspace(error=str(exc)), 400
        finally:
            inference_slot.release()
        metrics = result if isinstance(result, InferenceResult) else None
        summary = metrics.text if metrics else result
        if not isinstance(summary, str) or not summary.strip():
            return render_workspace(error="Summarization failed. Please try again."), 503
        if save:
            if not save_summary(user_id, summary, retention, token_digest):
                return render_workspace(error="Your session expired or was revoked. Sign in again to save a summary."), 403
        return render_workspace(summary=summary, original=text, saved=save, metrics=metrics,
                                stats=describe_result(text, summary))

    return bp
