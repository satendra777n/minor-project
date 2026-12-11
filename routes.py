from functools import wraps
from secrets import token_hex

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from models import (
    db, User, Profile, Resume, Job, ProgrammingLanguage,
    SkillGap, Assessment, AssessmentResult, WeakArea, Reassessment, Progress,
)
from data.jobs_data import JOB_REQUIREMENTS
from utils.resume_parser import extract_text, detect_skills
from utils.skill_matcher import compute_skill_gap
from utils.assessment_engine import get_questions, score_assessment
from utils.recommender import get_recommendations

web = Blueprint("web", __name__)
ALLOWED_EXTENSIONS = {"pdf", "docx"}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            session.clear()
            flash("Please log in to continue.", "warning")
            return redirect(url_for("web.login"))
        return view(*args, **kwargs)
    return wrapped


def current_user():
    uid = session.get("user_id")
    return db.session.get(User, uid) if uid else None


def update_progress(user_id, stage):
    prog = Progress.query.filter_by(user_id=user_id).first()
    if not prog:
        prog = Progress(user_id=user_id, stage=stage)
        db.session.add(prog)
    else:
        prog.stage = stage


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ---------- Part 1: onboarding ----------
@web.route("/")
def landing():
    return render_template("landing.html")


@web.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("web.register"))
        if len(name) > 120 or len(email) > 120 or "@" not in email or not 8 <= len(password) <= 128:
            flash("Enter a valid email and a password between 8 and 128 characters.", "danger")
            return redirect(url_for("web.register"))
        if email == "demo@careergps.com" or User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "danger")
            return redirect(url_for("web.register"))

        user = User(name=name, email=email, password_hash=generate_password_hash(password))
        db.session.add(user)
        try:
            db.session.flush()
            db.session.add(Profile(user_id=user.id))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("An account with this email already exists.", "danger")
            return redirect(url_for("web.register"))

        session.clear()
        session["user_id"] = user.id
        flash("Account created! Let's build your profile.", "success")
        return redirect(url_for("web.profile"))
    return render_template("register.html")


@web.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and email != "demo@careergps.com" and len(password) <= 128 and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            flash(f"Welcome back, {user.name}!", "success")
            return redirect(url_for("web.profile"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@web.post("/demo-login")
def demo_login():
    if not current_app.config["DEMO_ENABLED"]:
        abort(404)
    demo = User(
        name="Demo Candidate",
        email=f"demo-{token_hex(16)}@example.invalid",
        password_hash=generate_password_hash(token_hex(32)),
    )
    db.session.add(demo)
    db.session.flush()
    db.session.add(Profile(user_id=demo.id, skills="JavaScript"))
    db.session.commit()
    session.clear()
    session["user_id"] = demo.id
    return redirect(url_for("web.target_job"))


@web.post("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("web.landing"))


@web.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user()
    prof = user.profile or Profile(user_id=user.id)
    if request.method == "POST":
        prof.education = request.form.get("education", "").strip()
        prof.skills = request.form.get("skills", "").strip()
        prof.experience = request.form.get("experience", "").strip()
        db.session.add(prof)
        db.session.commit()
        flash("Profile updated.", "success")
        return redirect(url_for("web.resume_upload"))
    return render_template("profile.html", user=user, profile=prof)


@web.route("/resume/upload", methods=["GET", "POST"])
@login_required
def resume_upload():
    user = current_user()
    if request.method == "POST":
        file = request.files.get("resume")
        if not file or file.filename == "":
            flash("Please choose a PDF or DOCX file.", "danger")
            return redirect(url_for("web.resume_upload"))
        if not allowed_file(file.filename):
            flash("Only PDF and DOCX files are supported.", "danger")
            return redirect(url_for("web.resume_upload"))

        filename = secure_filename(file.filename)
        if not allowed_file(filename):
            flash("Choose a file with a valid PDF or DOCX filename.", "danger")
            return redirect(url_for("web.resume_upload"))
        try:
            text = extract_text(file.stream, filename)
        except ValueError as error:
            flash(str(error), "danger")
            return redirect(url_for("web.resume_upload"))
        skills_found = detect_skills(text)

        resume = Resume(
            user_id=user.id, filename=filename,
            extracted_text="",
            extracted_skills=", ".join(skills_found),
        )
        db.session.add(resume)

        # merge resume skills into profile skills (union, de-duplicated)
        prof = user.profile or Profile(user_id=user.id)
        existing = {s.strip() for s in (prof.skills or "").split(",") if s.strip()}
        merged = sorted(existing.union(skills_found))
        prof.skills = ", ".join(merged)
        db.session.add(prof)
        update_progress(user.id, "resume_analysis")
        db.session.commit()
        return redirect(url_for("web.resume_analysis"))
    return render_template("resume_upload.html")


@web.route("/resume/analysis")
@login_required
def resume_analysis():
    user = current_user()
    resume = Resume.query.filter_by(user_id=user.id).order_by(Resume.id.desc()).first()
    return render_template("resume_analysis.html", user=user, resume=resume, profile=user.profile)


@web.route("/target-job", methods=["GET", "POST"])
@login_required
def target_job():
    user = current_user()
    jobs = list(JOB_REQUIREMENTS.keys())
    if request.method == "POST":
        job_title = request.form.get("job_title")
        if job_title not in JOB_REQUIREMENTS:
            flash("Please select a valid target job.", "danger")
            return redirect(url_for("web.target_job"))

        job = Job.query.filter_by(title=job_title).first_or_404()
        prof = user.profile
        prof.target_job_id = job.id

        candidate_skills = [s.strip() for s in (prof.skills or "").split(",") if s.strip()]
        gap = compute_skill_gap(candidate_skills, job_title)

        skill_gap = SkillGap(
            user_id=user.id, job_id=job.id,
            matched=", ".join(gap["matched"]),
            missing=", ".join(gap["missing"]),
            weak=", ".join(gap["weak"]),
        )
        db.session.add(skill_gap)
        update_progress(user.id, "skill_gap")
        db.session.commit()
        return redirect(url_for("web.skill_gap_dashboard"))
    return render_template("target_job.html", jobs=jobs)


# ---------- Part 2: skill gap + assessment ----------
def latest_results(user_id):
    latest_ids = (db.select(db.func.max(AssessmentResult.id))
                  .filter_by(user_id=user_id)
                  .group_by(AssessmentResult.language_id))
    results = (AssessmentResult.query.options(db.joinedload(AssessmentResult.language))
               .filter(AssessmentResult.id.in_(latest_ids)).all())
    return {result.language.name: result for result in results}


def job_skill_gap(user, job, results):
    skills = (user.profile.skills or "").split(",")
    demonstrated = [name for name, result in results.items() if result.score_percent >= 50]
    weak = [name for name, result in results.items() if result.score_percent < 50]
    return compute_skill_gap(skills + demonstrated + weak, job.title, weak)


@web.route("/skill-gap")
@login_required
def skill_gap_dashboard():
    user = current_user()
    job = db.session.get(Job, user.profile.target_job_id) if user.profile.target_job_id else None
    if job is None:
        flash("Select a target job first to see your skill gap.", "info")
        return redirect(url_for("web.target_job"))
    gap = job_skill_gap(user, job, latest_results(user.id))
    return render_template("skill_gap.html", gap=gap, job=job)


@web.route("/missing-languages")
@login_required
def missing_languages():
    user = current_user()
    job = db.session.get(Job, user.profile.target_job_id) if user.profile.target_job_id else None
    if job is None:
        return redirect(url_for("web.target_job"))
    results = latest_results(user.id)
    gap = job_skill_gap(user, job, results)
    return render_template(
        "missing_language.html", missing=gap["missing"], weak=gap["weak"],
        matched=gap["matched"], latest_scores=results,
    )


@web.route("/assessment/<path:language>", methods=["GET", "POST"])
@login_required
def assessment(language):
    user = current_user()
    questions = get_questions(language)
    if not questions:
        flash(f"No assessment is available yet for {language}.", "warning")
        return redirect(url_for("web.missing_languages"))

    lang_obj = ProgrammingLanguage.query.filter_by(name=language).first_or_404()
    previous = (AssessmentResult.query.filter_by(user_id=user.id, language_id=lang_obj.id)
                .order_by(AssessmentResult.id.desc()).first())
    if previous:
        return redirect(url_for("web.reassessment", language=language), code=303)

    if request.method == "POST":
        answers = {str(q["id"]): request.form.get(f'q_{q["id"]}') for q in questions}
        if any(answers[str(q["id"])] not in q["options"] for q in questions):
            flash("Answer every question before submitting.", "warning")
            return redirect(request.path)
        result_data = score_assessment(language, answers)
        assess = Assessment(user_id=user.id, language_id=lang_obj.id, attempt_number=1)
        db.session.add(assess)
        db.session.flush()

        result = AssessmentResult(
            assessment_id=assess.id, user_id=user.id, language_id=lang_obj.id,
            total_questions=result_data["total_questions"],
            correct_answers=result_data["correct_answers"],
            incorrect_answers=result_data["incorrect_answers"],
            score_percent=result_data["score_percent"],
            skill_level=result_data["skill_level"],
            attempt_number=1,
        )
        db.session.add(result)
        db.session.flush()
        for topic in result_data["weak_areas"]:
            db.session.add(WeakArea(result_id=result.id, topic=topic))
        update_progress(user.id, "programming_assessment")
        db.session.commit()
        return redirect(url_for("web.assessment_result", result_id=result.id))

    return render_template("assessment.html", language=language, questions=questions)


@web.route("/assessment/result/<int:result_id>")
@login_required
def assessment_result(result_id):
    result = AssessmentResult.query.filter_by(id=result_id, user_id=current_user().id).first_or_404()
    weak_topics = [w.topic for w in result.weak_areas]
    return render_template("assessment_result.html", result=result, weak_topics=weak_topics)


# ---------- Part 3: learning + reassessment ----------
@web.route("/learning/<path:language>")
@login_required
def learning_recommendations(language):
    user = current_user()
    result = (AssessmentResult.query.join(ProgrammingLanguage)
              .filter(AssessmentResult.user_id == user.id, ProgrammingLanguage.name == language)
              .order_by(AssessmentResult.id.desc()).first())
    weak_topics = [w.topic for w in result.weak_areas] if result else []
    recommendations = get_recommendations(language, weak_topics)
    return render_template("learning_recommendations.html", language=language,
                            result=result, recommendations=recommendations)


@web.route("/reassessment/<path:language>", methods=["GET", "POST"])
@login_required
def reassessment(language):
    user = current_user()
    questions = get_questions(language)
    lang_obj = ProgrammingLanguage.query.filter_by(name=language).first()

    if not questions or lang_obj is None:
        abort(404)

    previous = (AssessmentResult.query.filter_by(user_id=user.id, language_id=lang_obj.id)
                .order_by(AssessmentResult.id.desc()).first())
    if not previous:
        flash("Take the initial assessment before reassessing.", "warning")
        return redirect(url_for("web.assessment", language=language))

    if request.method == "POST":
        answers = {qid.replace("q_", ""): val for qid, val in request.form.items() if qid.startswith("q_")}
        if any(answers.get(str(q["id"])) not in q["options"] for q in questions):
            flash("Answer every question before submitting.", "warning")
            return redirect(request.path)
        result_data = score_assessment(language, answers)
        next_attempt = previous.attempt_number + 1

        assess = Assessment(user_id=user.id, language_id=lang_obj.id, attempt_number=next_attempt)
        db.session.add(assess)
        db.session.flush()

        new_result = AssessmentResult(
            assessment_id=assess.id, user_id=user.id, language_id=lang_obj.id,
            total_questions=result_data["total_questions"],
            correct_answers=result_data["correct_answers"],
            incorrect_answers=result_data["incorrect_answers"],
            score_percent=result_data["score_percent"],
            skill_level=result_data["skill_level"],
            attempt_number=next_attempt,
        )
        db.session.add(new_result)
        db.session.flush()
        for topic in result_data["weak_areas"]:
            db.session.add(WeakArea(result_id=new_result.id, topic=topic))

        improvement = round(result_data["score_percent"] - previous.score_percent, 1)
        reassess = Reassessment(
            user_id=user.id, language_id=lang_obj.id,
            before_score=previous.score_percent,
            after_score=result_data["score_percent"],
            improvement=improvement,
        )
        db.session.add(reassess)
        update_progress(user.id, "reassessment")
        db.session.commit()
        return redirect(url_for("web.reassessment_result", reassessment_id=reassess.id))

    return render_template("assessment.html", language=language, questions=questions, is_reassessment=True)


@web.route("/reassessment/result/<int:reassessment_id>")
@login_required
def reassessment_result(reassessment_id):
    reassess = Reassessment.query.filter_by(id=reassessment_id, user_id=current_user().id).first_or_404()
    return render_template("reassessment_result.html", reassess=reassess)


# ---------- Part 4: dashboards ----------
@web.route("/progress")
@login_required
def progress_dashboard():
    user = current_user()
    reassessments = Reassessment.query.filter_by(user_id=user.id).order_by(Reassessment.id).all()
    all_results = (AssessmentResult.query.filter_by(user_id=user.id)
                   .order_by(AssessmentResult.language_id, AssessmentResult.attempt_number).all())
    return render_template("progress_dashboard.html", reassessments=reassessments, results=all_results)


@web.route("/readiness")
@login_required
def readiness_dashboard():
    user = current_user()
    job = db.session.get(Job, user.profile.target_job_id) if user.profile.target_job_id else None
    if job is None:
        flash("Select your target job to see career readiness.", "info")
        return redirect(url_for("web.target_job"))

    required = JOB_REQUIREMENTS.get(job.title, [])
    results = latest_results(user.id)

    per_language = []
    total_score = 0
    for lang_name in required:
        latest = results.get(lang_name)
        score = latest.score_percent if latest else 0.0
        total_score += score
        per_language.append({
            "language": lang_name,
            "score": score,
            "level": latest.skill_level if latest else "Not assessed",
            "weak_areas": [w.topic for w in latest.weak_areas] if latest else [],
        })

    overall_readiness = round(total_score / len(required), 1) if required else 0.0

    return render_template("readiness_dashboard.html", job=job, per_language=per_language,
                            overall_readiness=overall_readiness)

