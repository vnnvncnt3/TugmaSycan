from django.test import TestCase
from django.urls import reverse

from apps.resumes.extraction import find_skills
from apps.users.models import User

from .models import Skill, SkillAlias
from .utils import skill_terms


def make_user(email='ana@example.com'):
    user = User.objects.create(email=email, first_name='Ana', last_name='Reyes')
    user.set_password('Str0ng!pass99')
    user.save()
    return user


class SkillAliasTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user())
        self.skill = Skill.objects.create(skill_name='JavaScript')
        self.add_url = reverse('skills:alias_add')

    def add(self, alias, **extra):
        return self.client.post(self.add_url, {'skill': self.skill.pk, 'alias': alias, **extra})

    def test_a_synonym_can_be_added_and_the_page_returns_to_where_it_was(self):
        response = self.add('  JS ', next='/skills/?q=java')
        self.assertRedirects(response, '/skills/?q=java', fetch_redirect_response=False)
        self.assertEqual(list(self.skill.aliases.values_list('alias', flat=True)), ['JS'])

    def test_an_outside_return_address_is_ignored(self):
        response = self.add('JS', next='https://evil.example.com/')
        self.assertRedirects(response, reverse('skills:list'), fetch_redirect_response=False)

    def test_the_same_synonym_cannot_be_used_twice_whatever_its_capitals(self):
        self.add('JS')
        self.add('js')
        self.assertEqual(SkillAlias.objects.count(), 1)

    def test_a_synonym_cannot_belong_to_two_skills(self):
        other = Skill.objects.create(skill_name='Java')
        self.add('JS')
        self.client.post(self.add_url, {'skill': other.pk, 'alias': 'JS'})
        self.assertEqual(SkillAlias.objects.count(), 1)

    def test_a_synonym_cannot_be_the_name_of_another_skill(self):
        Skill.objects.create(skill_name='Java')
        self.add('java')
        self.assertEqual(SkillAlias.objects.count(), 0)

    def test_one_letter_synonyms_are_refused(self):
        self.add('J')
        self.assertEqual(SkillAlias.objects.count(), 0)

    def test_a_synonym_can_be_removed(self):
        alias = SkillAlias.objects.create(skill=self.skill, alias='JS')
        response = self.client.post(reverse('skills:alias_delete', args=[alias.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SkillAlias.objects.count(), 0)

    def test_removing_needs_a_post(self):
        alias = SkillAlias.objects.create(skill=self.skill, alias='JS')
        self.assertEqual(self.client.get(reverse('skills:alias_delete', args=[alias.pk])).status_code, 405)

    def test_login_is_required(self):
        self.client.logout()
        self.assertEqual(self.add('JS').status_code, 302)
        self.assertEqual(SkillAlias.objects.count(), 0)

    def test_the_skills_page_lists_synonyms_and_search_finds_a_skill_by_its_synonym(self):
        SkillAlias.objects.create(skill=self.skill, alias='JS')
        Skill.objects.create(skill_name='Python')
        page = self.client.get(reverse('skills:list'), {'q': 'js'})
        self.assertContains(page, 'JavaScript')
        self.assertNotContains(page, '<td>Python</td>')
        self.assertContains(page, 'Remove synonym JS')


class FindSkillsWithSynonymsTests(TestCase):
    def setUp(self):
        self.skill = Skill.objects.create(skill_name='JavaScript')
        SkillAlias.objects.create(skill=self.skill, alias='JS')
        SkillAlias.objects.create(skill=self.skill, alias='ECMAScript')

    def test_terms_start_with_the_name(self):
        self.assertEqual(skill_terms(self.skill), ['JavaScript', 'ECMAScript', 'JS'])

    def test_a_synonym_finds_the_skill(self):
        self.assertEqual(find_skills('Built dashboards in JS and SQL.', [self.skill]), [self.skill])

    def test_matching_ignores_capital_letters(self):
        self.assertEqual(find_skills('built things with ecmascript', [self.skill]), [self.skill])

    def test_a_synonym_inside_a_longer_word_does_not_count(self):
        self.assertEqual(find_skills('Worked on JSON and JSP pages.', [self.skill]), [])

    def test_symbols_in_a_synonym_are_taken_literally(self):
        cpp = Skill.objects.create(skill_name='C Plus Plus')
        SkillAlias.objects.create(skill=cpp, alias='C++')
        self.assertEqual(find_skills('Wrote drivers in C++.', [cpp]), [cpp])
        self.assertEqual(find_skills('Wrote drivers in C.', [cpp]), [])