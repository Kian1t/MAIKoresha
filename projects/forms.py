from django import forms
from django.forms import inlineformset_factory

from club.models import Profile, Project
from .models import TeamOpening


class MemberChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} · {obj.study_group}" if obj.study_group else obj.name


class TeamMemberForm(forms.Form):
    profile = MemberChoice(label="Участник", queryset=Profile.objects.none())
    role = forms.CharField(label="Роль в команде", max_length=100, required=False)

    def __init__(self, project, *args):
        super().__init__(*args)
        self.fields["profile"].queryset = Profile.objects.filter(
            member__is_active=True, member__user__is_active=True,
        ).exclude(pk=project.owner_id).only("pk", "name", "study_group")


class OpeningForm(forms.ModelForm):
    class Meta:
        model = TeamOpening
        fields = ["role", "skills", "closed"]
        widgets = {"role": forms.TextInput(attrs={"placeholder": "Например, фронтенд-разработчик"}),
                   "skills": forms.CheckboxSelectMultiple()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["skills"].queryset = self.fields["skills"].queryset.order_by("category", "name")


OpeningFormSet = inlineformset_factory(Project, TeamOpening, form=OpeningForm, extra=1, can_delete=False)
