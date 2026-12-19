from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from security import current_user, limiter, login_required
from services.documents import extract_text_from_file
from services.inference import (InferenceResult, InputLimit, InferenceBusy, InferenceBudgetExceeded,
                                InferenceUnavailable)
from services.history import RETENTION_CHOICES, delete_summaries, history_page, save_summary


def create_summary_blueprint(run_model, inference_slot):
    bp = Blueprint("summaries", __name__)

    @bp.get("/")
    def landing():
        return render_template("landing.html")

    @bp.get("/dashboard")
    @login_required
    def dashboard():
        page = request.args.get("page", "1")
        if not page.isascii() or not page.isdigit() or len(page) > 6:
            abort(400)
        page = int(page)
        order = request.args.get("order", "newest")
        if page < 1 or page > 100000 or order not in {"newest", "oldest"}:
            abort(400)
        result = history_page(current_user().id, page, current_app.config["HISTORY_PAGE_SIZE"], order)
        if page > 1 and not result.items:
            abort(404)
        return render_template("dashboard.html", pagination=result, summaries=result.items, order=order)

    @bp.post("/delete_summary/<int:summary_id>")
    @login_required
    def delete_summary(summary_id):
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
        if request.method == "GET":
            return render_template("summarizer.html")
        text = request.form.get("text", "")
        uploaded = request.files.get("file")
        save = request.form.get("save_summary") == "yes"
        retention = request.form.get("retention", "30")
        user = current_user()
        if not inference_slot.acquire(blocking=False):
            return render_template("summarizer.html", error="Summarization is busy. Try again shortly."), 503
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
                result = run_model(text)
            except InputLimit:
                return render_template("summarizer.html", error="Document exceeds the model token limit or contains no usable text. Try a shorter document."), 400
            except InferenceBudgetExceeded:
                return render_template("summarizer.html", error="Document exceeded the inference budget. Try a shorter document."), 503
            except InferenceBusy:
                return render_template("summarizer.html", error="Summarization is busy. Try again shortly."), 503
            except InferenceUnavailable:
                current_app.logger.warning("Summarization model unavailable")
                return render_template("summarizer.html", error="Summarization model is temporarily unavailable. Please try again."), 503
            except Exception:
                current_app.logger.warning("Summarization failed")
                return render_template("summarizer.html", error="Summarization failed. Please try again."), 503
        except ValueError as exc:
            return render_template("summarizer.html", error=str(exc)), 400
        finally:
            inference_slot.release()
        metrics = result if isinstance(result, InferenceResult) else None
        summary = metrics.text if metrics else result
        if not isinstance(summary, str) or not summary.strip():
            return render_template("summarizer.html", error="Summarization failed. Please try again."), 503
        if save:
            save_summary(user.id, summary, retention)
        return render_template("summarizer.html", summary=summary, original=text, saved=save, metrics=metrics)

    return bp
