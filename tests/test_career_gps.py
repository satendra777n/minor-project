import io
import re
import unittest

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import create_app, initialize_database
from models import AssessmentResult, Reassessment, Resume, db
from utils.assessment_engine import get_questions, score_assessment
from utils.resume_parser import detect_skills


class CareerGpsTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "DEMO_ENABLED": True,
        })
        with self.app.app_context():
            initialize_database()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.engine.dispose()

    def post(self, path, data=None, token_page=None, client=None):
        client = client or self.client
        page = client.get(token_page or path)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        self.assertIsNotNone(token)
        return client.post(path, data={**(data or {}), "csrf_token": token[1].decode()})

    def register(self, client=None, email="candidate@example.com"):
        return self.post("/register", {
            "name": "Test Candidate", "email": email, "password": "sample-password",
        }, client=client)

    def test_candidate_journey_and_result_ownership(self):
        self.assertEqual(self.register().status_code, 302)
        self.assertEqual(self.post("/profile", {"skills": "JavaScript"}).status_code, 302)
        document = Document()
        document.add_paragraph("Experience with Python and C++.")
        stream = io.BytesIO()
        document.save(stream)
        stream.seek(0)
        self.assertEqual(self.post("/resume/upload", {"resume": (stream, "sample.docx")}).status_code, 302)
        analysis = self.client.get("/resume/analysis")
        self.assertIn(b"Python", analysis.data)
        self.assertIn(b"C++", analysis.data)
        self.assertEqual(self.client.get("/static/uploads/sample.docx").status_code, 404)
        with self.app.app_context():
            self.assertEqual(Resume.query.one().extracted_text, "")

        self.assertEqual(self.post("/target-job", {"job_title": "Full Stack Developer"}).status_code, 302)
        self.assertEqual(self.client.get("/skill-gap").status_code, 200)
        self.assertEqual(self.client.get("/missing-languages").status_code, 200)
        self.assertIn(b"0.0%", self.client.get("/readiness").data)
        self.assertEqual(self.post("/assessment/Python", {"q_0": "a"}).status_code, 302)
        with self.app.app_context():
            self.assertEqual(AssessmentResult.query.count(), 0)
        questions = get_questions("Python")
        wrong = {f"q_{q['id']}": next(key for key in q["options"] if key != q["correct"]) for q in questions}
        correct = {f"q_{q['id']}": q["correct"] for q in questions}
        first = self.post("/assessment/Python", wrong)
        self.assertEqual(self.client.get(first.location).status_code, 200)
        self.assertEqual(self.client.get("/learning/Python").status_code, 200)
        second = self.post("/reassessment/Python", correct)
        self.assertEqual(self.client.get(second.location).status_code, 200)
        self.assertIn(b"33.3%", self.client.get("/readiness").data)
        self.assertEqual(self.client.get("/progress").status_code, 200)
        with self.app.app_context():
            self.assertEqual(Reassessment.query.one().improvement, 100.0)
        other = self.app.test_client()
        self.register(other, "other@example.com")
        self.assertEqual(other.get(first.location).status_code, 404)
        self.assertEqual(other.get(second.location).status_code, 404)

    def test_csrf_logout_and_bad_resume(self):
        self.assertEqual(self.client.post("/register", data={}).status_code, 400)
        self.register()
        self.assertEqual(self.client.get("/logout").status_code, 405)
        self.assertEqual(self.client.get("/reassessment/unknown").status_code, 404)
        self.assertEqual(self.client.get("/assessment/HTML/CSS").status_code, 200)
        self.assertEqual(self.post("/resume/upload", {"resume": (io.BytesIO(b"bad"), "bad.pdf")}).status_code, 302)
        with self.app.app_context():
            self.assertEqual(Resume.query.count(), 0)
        self.assertEqual(self.post("/logout", token_page="/profile").status_code, 302)
        self.assertTrue(self.client.get("/profile").location.endswith("/login"))

    def test_text_pdf_upload(self):
        self.register()
        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }),
            }),
        })
        contents = DecodedStreamObject()
        contents.set_data(b"BT /F1 12 Tf 20 250 Td (Python and SQL) Tj ET")
        page[NameObject("/Contents")] = contents
        stream = io.BytesIO()
        writer.write(stream)
        stream.seek(0)
        response = self.post("/resume/upload", {"resume": (stream, "sample.pdf")})
        self.assertTrue(response.location.endswith("/resume/analysis"))
        with self.app.app_context():
            self.assertEqual(Resume.query.one().extracted_skills, "Python, SQL")

    def test_demo_sessions_are_isolated(self):
        other = self.app.test_client()
        for client in (self.client, other):
            self.assertEqual(self.post("/demo-login", token_page="/", client=client).status_code, 302)
        with self.client.session_transaction() as first, other.session_transaction() as second:
            self.assertNotEqual(first["user_id"], second["user_id"])

    def test_catalog_and_scoring(self):
        self.assertEqual(detect_skills("Python and C++."), ["Python", "C++"])
        self.assertEqual(score_assessment("Python", {})["score_percent"], 0.0)
        for language in ("Python", "JavaScript", "SQL", "Java", "C++", "HTML/CSS"):
            questions = get_questions(language)
            answers = {q["id"]: q["correct"] for q in questions}
            self.assertEqual(score_assessment(language, answers)["score_percent"], 100.0)
