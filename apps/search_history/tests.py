import csv
import io
from datetime import date

from django.test import TestCase
from django.urls import reverse
from pypdf import PdfReader

from apps.job_requirements.models import JobRequirement, RequirementCriterion
from apps.resumes.models import Experience, Resume, ResumeBatch, ResumeSkill
from apps.scoring.services import score_batches
from apps.skills.models import Skill
from apps.user_settings.models import UserSettings
from apps.users.models import User

from .models import SearchHistory

CriterionType = RequirementCriterion.CriterionType


def make_user(email):
    user = User.objects.create(email=email, first_name='Ana', last_name='Reyes')
    user.set_password('Str0ng!pass99')
    user.save()
    return user


class ExportTests(TestCase):
    def setUp(self):
        self.user = make_user('ana@example.com')
        self.client.force_login(self.user)
        python = Skill.objects.create(skill_name='Python')
        teaching = Skill.objects.create(skill_name='Teaching')
        self.requirement = JobRequirement.objects.create(user=self.user, title='Junior Teacher')
        RequirementCriterion.objects.create(job_requirement=self.requirement, skill=python, criterion_type=CriterionType.SKILL)
        RequirementCriterion.objects.create(job_requirement=self.requirement, skill=teaching,
                                            criterion_type=CriterionType.EXPERIENCE, min_years=2)
        self.batch = ResumeBatch.objects.create(user=self.user, batch_name='Batch 1')
        self.top = self.make_resume('Ana Reyes', 'ana@mail.com', [python, teaching], years=3)
        self.second = self.make_resume('=HYPERLINK("http://evil")', '', [python])
        self.search = SearchHistory.objects.create(user=self.user, job_requirement=self.requirement)
        score_batches(self.search, [self.batch])

    def make_resume(self, name, email, skills, years=0):
        resume = Resume.objects.create(batch=self.batch, candidate_name=name, candidate_email=email,
                                       file_path=f'resumes/x/{name[:5]}.pdf', raw_text='',
                                       status=Resume.Status.PARSED)
        ResumeSkill.objects.bulk_create(ResumeSkill(resume=resume, skill=s) for s in skills)
        if years:
            Experience.objects.create(resume=resume, company='Acme', title='Teaching assistant',
                                      start_date=date(2020, 1, 1), end_date=date(2020 + years, 1, 1))
        return resume

    def export(self, **params):
        return self.client.get(reverse('search_history:export', args=[self.search.pk]), params)

    def csv_rows(self, response):
        return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))

    def test_csv_has_one_row_per_candidate_in_rank_order(self):
        response = self.export(type='csv', fair='0')
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment; filename="screening_junior-teacher_', response['Content-Disposition'])
        rows = self.csv_rows(response)
        self.assertEqual(rows[0][:8], ['Rank', 'Candidate', 'Email', 'Batch', 'Score', 'Met', 'Partial', 'Missing'])
        self.assertEqual(rows[0][8:], ['Python (Skill)', 'Teaching (Experience, 2+ yrs)'])
        self.assertEqual(rows[1][:2], ['1', 'Ana Reyes'])
        self.assertEqual(rows[1][4:], ['100.00', '2', '0', '0', 'Met', 'Met'])
        self.assertEqual(rows[2][4:], ['50.00', '1', '0', '1', 'Met', 'Missing'])

    def test_text_that_looks_like_a_formula_is_neutralised(self):
        rows = self.csv_rows(self.export(type='csv', fair='0'))
        self.assertTrue(rows[2][1].startswith("'="))

    def test_fair_review_hides_names_and_emails(self):
        body = self.export(type='csv', fair='1').content.decode('utf-8-sig')
        self.assertNotIn('Ana Reyes', body)
        self.assertNotIn('ana@mail.com', body)
        self.assertIn(f'Candidate #{self.top.pk}', body)
        self.assertIn('Email hidden', body)

    def test_saved_fair_review_default_applies_when_the_page_sends_nothing(self):
        UserSettings.objects.update_or_create(user=self.user, defaults={'default_fair_review': True})
        self.assertNotIn('Ana Reyes', self.export(type='csv').content.decode('utf-8-sig'))

    def test_pdf_is_a_readable_report(self):
        response = self.export(type='pdf', fair='0')
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))
        text = ' '.join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)
        for expected in ('Junior Teacher', 'Ranking', 'Match breakdown', 'Ana Reyes', 'Python (Skill)'):
            self.assertIn(expected, text)

    def test_default_type_comes_from_settings(self):
        UserSettings.objects.update_or_create(user=self.user, defaults={'export_format': 'PDF'})
        self.assertEqual(self.export().get('Content-Type'), 'application/pdf')

    def test_unknown_type_is_rejected(self):
        self.assertEqual(self.export(type='exe').status_code, 400)

    def test_nobody_else_can_export_it(self):
        self.client.force_login(make_user('ben@example.com'))
        self.assertEqual(self.export(type='csv').status_code, 404)

    def test_login_is_required(self):
        self.client.logout()
        self.assertEqual(self.export(type='csv').status_code, 302)

    def test_empty_screening_goes_back_with_a_message(self):
        empty = SearchHistory.objects.create(user=self.user, job_requirement=self.requirement)
        response = self.client.get(reverse('search_history:export', args=[empty.pk]), {'type': 'csv'}, follow=True)
        self.assertContains(response, 'no results to export')

    def test_results_page_offers_both_formats(self):
        page = self.client.get(reverse('search_history:detail', args=[self.search.pk]))
        self.assertContains(page, 'Export CSV')
        self.assertContains(page, 'or PDF')