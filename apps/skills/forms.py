from django import forms

from .models import Skill, SkillAlias
from .utils import normalize_skill_name


class SkillForm(forms.ModelForm):
    class Meta:
        model = Skill
        fields = ['skill_name']
        labels = {'skill_name': 'Skill or keyword'}
        widgets = {
            'skill_name': forms.TextInput(attrs={
                'placeholder': 'e.g. Python, AWS Cloud Practitioner, Filipino',
                'autocomplete': 'off',
            }),
        }

    def clean_skill_name(self):
        name = normalize_skill_name(self.cleaned_data['skill_name'])
        if not name:
            raise forms.ValidationError('Enter a skill name.')
        existing = Skill.objects.filter(skill_name__iexact=name).first()
        if existing:
            raise forms.ValidationError(f'"{existing.skill_name}" is already in the library.')
        return name

class SkillAliasForm(forms.ModelForm):
    class Meta:
        model = SkillAlias
        fields = ['skill', 'alias']

    def clean_alias(self):
        alias = normalize_skill_name(self.cleaned_data['alias'])
        if len(alias) < 2:
            raise forms.ValidationError('A synonym needs at least two characters.')
        if Skill.objects.filter(skill_name__iexact=alias).exists():
            raise forms.ValidationError(f'"{alias}" is already a skill in the library.')
        taken = SkillAlias.objects.filter(alias__iexact=alias).select_related('skill').first()
        if taken:
            raise forms.ValidationError(f'"{alias}" is already a synonym of "{taken.skill.skill_name}".')
        return alias

