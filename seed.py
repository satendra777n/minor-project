from data.jobs_data import ALL_LANGUAGES, JOB_REQUIREMENTS
from models import Job, ProgrammingLanguage, db


def seed_reference_data():
    """Add missing catalog identities while keeping existing foreign keys valid."""
    languages = {language.name for language in ProgrammingLanguage.query.all()}
    jobs = {job.title for job in Job.query.all()}
    db.session.add_all(ProgrammingLanguage(name=name) for name in ALL_LANGUAGES if name not in languages)
    db.session.add_all(Job(title=title) for title in JOB_REQUIREMENTS if title not in jobs)
    db.session.commit()
