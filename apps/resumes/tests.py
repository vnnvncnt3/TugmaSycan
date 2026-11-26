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