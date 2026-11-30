from django.db import models
from django.db.models.functions import Lower

# Create your models here.
class Skill(models.Model):
    skill_name = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return self.skill_name


class SkillAlias(models.Model):
    """Another way of writing a skill, for example 'JS' for 'JavaScript'."""
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name='aliases')
    alias = models.CharField(max_length=50)

    class Meta:
        ordering = ['alias']
        constraints = [
            # One synonym can point to one skill only, whatever its capital letters.
            models.UniqueConstraint(Lower('alias'), name='unique_skill_alias_lower'),
        ]

    def __str__(self):
        return f'{self.alias} -> {self.skill.skill_name}'