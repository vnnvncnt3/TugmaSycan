import shutil
import tempfile
from io import BytesIO

from django.contrib.messages import get_messages
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from docx import Document
from reportlab.pdfgen import canvas

from datetime import date

from django.test import SimpleTestCase, TestCase

from apps.users.models import User

from .models import Experience, Resume, ResumeBatch
from .sections import (
    anonymize_text, clean_text, detect_name, parse_sections, parse_date, save_sections, years_of_experience,
)

SAMPLE_RESUME = """Jane Doe
jane.doe@example.com | +63 917 123 4567
123 Mabini Street, Cebu City 6000

Experience
Software Engineer , 03/2018 to Current
Acme Corp - Cebu City , Philippines
Built web apps. She led a small team.
Intern , June 2016 - February 2017
Beta Labs - Manila , Philippines
Education
Bachelor of Science : Computer Science , 2016
Cebu Institute of Technology University - Cebu City
Certifications
AWS Certified Cloud Practitioner
Skills
Python, Django
"""


class ParseDateTests(SimpleTestCase):
    def test_formats(self):
        self.assertEqual(parse_date('08/2014'), date(2014, 8, 1))
        self.assertEqual(parse_date('August 2014'), date(2014, 8, 1))
        self.assertEqual(parse_date('2014'), date(2014, 1, 1))
        self.assertIsNone(parse_date('Current'))


class ParseSectionsTests(SimpleTestCase):
    def setUp(self):
        self.parsed = parse_sections(SAMPLE_RESUME)

    def test_experience(self):
        titles = [e['title'] for e in self.parsed['experience']]
        self.assertEqual(titles, ['Software Engineer', 'Intern'])
        first = self.parsed['experience'][0]
        self.assertEqual(first['company'], 'Acme Corp')
        self.assertEqual(first['start_date'], date(2018, 3, 1))
        self.assertIsNone(first['end_date'])  # still working there

    def test_education(self):
        entry = self.parsed['education'][0]
        self.assertEqual(entry['degree'], 'Bachelor of Science')
        self.assertEqual(entry['field_of_study'], 'Computer Science')
        self.assertEqual(entry['end_date'], date(2016, 1, 1))

    def test_certifications(self):
        self.assertEqual([c['certificate_name'] for c in self.parsed['certifications']],
                         ['AWS Certified Cloud Practitioner'])

    def test_clean_text_fixes_broken_characters(self):
        self.assertEqual(clean_text('Company â€“ City').replace('  ', ' '), 'Company - City')


class YearsOfExperienceTests(SimpleTestCase):
    class Entry:
        def __init__(self, title, start, end, description=''):
            self.title, self.start_date, self.end_date, self.description = title, start, end, description

    def test_overlaps_count_once(self):
        entries = [
            self.Entry('Teacher', date(2010, 1, 1), date(2012, 1, 1)),
            self.Entry('Teacher', date(2011, 1, 1), date(2013, 1, 1)),
        ]
        self.assertEqual(years_of_experience(entries, 'Teacher'), 3.0)

    def test_only_entries_that_mention_the_skill(self):
        entries = [
            self.Entry('Teacher', date(2010, 1, 1), date(2012, 1, 1)),
            self.Entry('Cashier', date(2012, 1, 1), date(2015, 1, 1)),
        ]
        self.assertEqual(years_of_experience(entries, 'Teacher'), 2.0)
        self.assertEqual(years_of_experience(entries), 5.0)

    def test_current_job_runs_until_today(self):
        entries = [self.Entry('Teacher', date(2020, 1, 1), None)]
        self.assertEqual(years_of_experience(entries, 'Teacher', today=date(2023, 1, 1)), 3.0)

    def test_single_date_counts_as_zero(self):
        entries = [self.Entry('Student Teacher', date(2012, 1, 1), date(2012, 1, 1))]
        self.assertEqual(years_of_experience(entries, 'Teacher'), 0.0)


class AnonymizeTextTests(SimpleTestCase):
    def test_hides_what_fair_review_promises(self):
        masked = anonymize_text(SAMPLE_RESUME, names=['Jane Doe'], schools=['Cebu Institute of Technology University'])
        for hidden in ('Jane', 'jane.doe@example.com', '917 123 4567', '123 Mabini Street', 'Cebu Institute'):
            self.assertNotIn(hidden, masked)
        self.assertNotIn(' She ', masked)
        # qualifications stay readable
        self.assertIn('Software Engineer', masked)
        self.assertIn('Python, Django', masked)

    def test_detect_name(self):
        self.assertEqual(detect_name(SAMPLE_RESUME), 'Jane Doe')
        self.assertEqual(detect_name('Math Teacher\nSkills\nPython'), '')


class SaveSectionsTests(TestCase):
    def test_saves_and_replaces_entries(self):
        user = User.objects.create(email='t@example.com')
        batch = ResumeBatch.objects.create(user=user, batch_name='B')
        resume = Resume.objects.create(batch=batch, candidate_name='Jane', candidate_email='',
                                       file_path='x.pdf', raw_text=SAMPLE_RESUME, status=Resume.Status.PARSED)
        save_sections(resume)
        save_sections(resume)  # running again must not duplicate
        self.assertEqual(resume.experience_entries.count(), 2)
        self.assertEqual(resume.education_entries.count(), 1)
        self.assertEqual(resume.certifications.count(), 1)
        self.assertIsInstance(resume.experience_entries.first(), Experience)


class ParserLayoutTests(SimpleTestCase):
    """Layouts found while testing with many different resumes."""

    def experience(self, text):
        return parse_sections(text)['experience']

    def test_title_company_and_dates_on_three_separate_lines(self):
        entry = self.experience('Experience\nSenior Python Developer\nAcme Software Inc.\nMarch 2019 - Present\n')[0]
        self.assertEqual((entry['title'], entry['company']), ('Senior Python Developer', 'Acme Software Inc.'))
        self.assertEqual(entry['start_date'], date(2019, 3, 1))

    def test_company_above_title_is_recognised_by_the_job_word(self):
        entry = self.experience('Experience\nAcme Corp\nSenior Developer\nMarch 2019 - Present\n')[0]
        self.assertEqual((entry['title'], entry['company']), ('Senior Developer', 'Acme Corp'))

    def test_pipe_separated_header(self):
        entry = self.experience('Experience\nAccountant | Deloitte Philippines | 2018 - 2023\n')[0]
        self.assertEqual((entry['title'], entry['company']), ('Accountant', 'Deloitte Philippines'))

    def test_bullets_are_description_not_company(self):
        text = 'Experience\nNetwork Technician, 2018 - 2021\n\x7f Installed routers\n\x7f Fixed LAN issues\n'
        entry = self.experience(text)[0]
        self.assertEqual(entry['company'], 'Not stated')
        self.assertIn('Installed routers', entry['description'])

    def test_company_name_with_an_abbreviation(self):
        entry = self.experience('Experience\nTeacher, 08/2015 to Current\nSt. Mary Academy - Cebu City\n')[0]
        self.assertEqual(entry['company'], 'St. Mary Academy')

    def test_field_of_study_before_a_comma_separated_school(self):
        text = 'Education\nBachelor of Science in Business Administration, Cebu Normal University, 2015\n'
        entry = parse_sections(text)['education'][0]
        self.assertEqual(entry['field_of_study'], 'Business Administration')
        self.assertEqual(entry['institution'], 'Cebu Normal University')

    def test_graduation_year_on_the_school_line(self):
        text = 'Education\nBachelor of Science in Information Technology\nCebu Normal University, 2016\n'
        self.assertEqual(parse_sections(text)['education'][0]['end_date'], date(2016, 1, 1))

    def test_ampersand_headings(self):
        text = 'EDUCATION & TRAINING\nBachelor of Arts in History, Silliman University, 2010\nLICENSES & CERTIFICATIONS\nCertified Public Accountant (CPA), 2018\n'
        parsed = parse_sections(text)
        self.assertEqual(len(parsed['education']), 1)
        self.assertEqual([c['certificate_name'] for c in parsed['certifications']], ['Certified Public Accountant (CPA), 2018'])

    def test_wrapped_certification_line_is_joined(self):
        text = 'Certifications\nLicensed Professional Teacher\n(LPT), 2015\n'
        self.assertEqual([c['certificate_name'] for c in parse_sections(text)['certifications']],
                         ['Licensed Professional Teacher (LPT), 2015'])

    def test_resume_without_headings_gives_no_sections_but_does_not_fail(self):
        parsed = parse_sections('Luis Garcia\nWorked at Acme from 2019 to 2024 building APIs.\n')
        self.assertEqual((parsed['experience'], parsed['education'], parsed['certifications']), ([], [], []))

    def test_private_use_bullets_are_cleaned(self):
        self.assertEqual(clean_text('Skills\n\uf0b7 Python').splitlines()[1], '\u2022 Python')


class NameDetectionTests(SimpleTestCase):
    def test_accented_and_all_capital_names(self):
        self.assertEqual(detect_name('Ni\u00f1o Pe\u00f1a Dela Rosa\nExperience'), 'Ni\u00f1o Pe\u00f1a Dela Rosa')
        self.assertEqual(detect_name('JOSE RIZAL PE\u00d1A\nAddress: x'), 'JOSE RIZAL PE\u00d1A')

    def test_common_first_lines_are_not_names(self):
        self.assertEqual(detect_name('Curriculum Vitae\nSkills\nPython'), '')
        self.assertEqual(detect_name('MATH TEACHER\nSkills\nPython'), '')

TEMP_MEDIA = tempfile.mkdtemp()


_DOCX_BYTES = {}


def docx_file(name, text):
    # python-docx stamps the save time into the file, so the same text saved a few seconds apart
    # gives different bytes (and a different hash). Build the bytes once per text and reuse them.
    if text not in _DOCX_BYTES:
        buffer = BytesIO()
        document = Document()
        document.add_paragraph(text)
        document.save(buffer)
        _DOCX_BYTES[text] = buffer.getvalue()
    return SimpleUploadedFile(name, _DOCX_BYTES[text], content_type='application/octet-stream')


def pdf_file(name, text):
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(72, 750, text)
    pdf.save()
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='application/pdf')


def make_user(email):
    user = User.objects.create(email=email, first_name='Ana', last_name='Reyes')
    user.set_password('Str0ng!pass99')
    user.save()
    return user


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class DuplicateAndOriginalFileTests(TestCase):
    TEXT = 'Python developer with five years of experience building Django web applications.'

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = make_user('ana@example.com')
        self.client.force_login(self.user)

    def upload(self, name, files):
        return self.client.post(reverse('resumes:upload'), {'batch_name': name, 'files': files})

    def warnings(self, response):
        return [m.message for m in get_messages(response.wsgi_request) if m.level_tag == 'warning']

    def test_hash_is_saved_for_every_resume(self):
        self.upload('A', [docx_file('ana.docx', self.TEXT)])
        self.assertEqual(len(Resume.objects.get().file_hash), 64)

    def test_same_content_under_another_name_is_flagged_but_still_saved(self):
        self.upload('Batch A', [docx_file('first.docx', self.TEXT)])
        response = self.upload('Batch B', [docx_file('renamed copy.docx', self.TEXT)])
        warning = ' '.join(self.warnings(response))
        self.assertIn('renamed copy.docx', warning)
        self.assertIn('already in "Batch A"', warning)
        self.assertEqual(Resume.objects.count(), 2)

    def test_same_file_twice_in_one_upload_is_flagged(self):
        response = self.upload('A', [docx_file('one.docx', self.TEXT), docx_file('two.docx', self.TEXT)])
        self.assertIn('listed twice in this upload', ' '.join(self.warnings(response)))

    def test_different_content_is_not_flagged(self):
        self.upload('A', [docx_file('one.docx', self.TEXT)])
        response = self.upload('B', [docx_file('two.docx', self.TEXT + ' Also knows SQL and Git.')])
        self.assertEqual(self.warnings(response), [])

    def test_other_users_files_are_never_compared(self):
        self.upload('A', [docx_file('one.docx', self.TEXT)])
        self.client.force_login(make_user('ben@example.com'))
        response = self.upload('B', [docx_file('one.docx', self.TEXT)])
        self.assertEqual(self.warnings(response), [])

    def test_adding_resumes_to_a_batch_also_checks_for_duplicates(self):
        self.upload('A', [docx_file('one.docx', self.TEXT)])
        batch = ResumeBatch.objects.get()
        response = self.client.post(reverse('resumes:batch_add_resumes', args=[batch.pk]),
                                    {'files': [docx_file('again.docx', self.TEXT)]})
        self.assertIn('again.docx', ' '.join(self.warnings(response)))

    def test_pdf_opens_in_the_browser_and_can_be_downloaded(self):
        self.upload('A', [pdf_file('cv.pdf', self.TEXT)])
        resume = Resume.objects.get()
        opened = self.client.get(reverse('resumes:resume_file', args=[resume.pk]))
        self.assertEqual(opened['Content-Type'], 'application/pdf')
        self.assertTrue(opened['Content-Disposition'].startswith('inline'))
        self.assertTrue(b''.join(opened.streaming_content).startswith(b'%PDF'))
        downloaded = self.client.get(reverse('resumes:resume_file', args=[resume.pk]), {'download': '1'})
        self.assertTrue(downloaded['Content-Disposition'].startswith('attachment'))

    def test_word_files_always_download(self):
        self.upload('A', [docx_file('cv.docx', self.TEXT)])
        response = self.client.get(reverse('resumes:resume_file', args=[Resume.objects.get().pk]))
        self.assertTrue(response['Content-Disposition'].startswith('attachment'))
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_nobody_else_can_open_the_original(self):
        self.upload('A', [docx_file('cv.docx', self.TEXT)])
        resume = Resume.objects.get()
        self.client.force_login(make_user('ben@example.com'))
        self.assertEqual(self.client.get(reverse('resumes:resume_file', args=[resume.pk])).status_code, 404)

    def test_login_is_required_for_the_original(self):
        self.upload('A', [docx_file('cv.docx', self.TEXT)])
        pk = Resume.objects.get().pk
        self.client.logout()
        self.assertEqual(self.client.get(reverse('resumes:resume_file', args=[pk])).status_code, 302)

    def test_a_missing_stored_file_is_a_404_not_a_crash(self):
        self.upload('A', [docx_file('cv.docx', self.TEXT)])
        resume = Resume.objects.get()
        default_storage.delete(resume.file_path)
        self.assertEqual(self.client.get(reverse('resumes:resume_file', args=[resume.pk])).status_code, 404)

    def test_resume_page_links_to_the_original(self):
        self.upload('A', [pdf_file('cv.pdf', self.TEXT)])
        page = self.client.get(reverse('resumes:resume_detail', args=[Resume.objects.get().pk]))
        self.assertContains(page, 'Download')
        self.assertContains(page, '>View</a>')