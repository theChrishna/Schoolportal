from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.managers import normalize_email_address as normalize_email

from .models import Institute, Membership
from .roles import ROLE_SCOPE, Role, Scope

User = get_user_model()

# Roles that can be assigned from the Access page. Platform admin is granted
# only with `manage.py grant_platform_admin`.
ASSIGNABLE_ROLES = [(r.value, r.label) for r in Role if r != Role.PLATFORM_ADMIN]


class GrantAccessForm(forms.Form):
    email = forms.EmailField(label="Person's email", help_text="The person must already have a login.")
    role = forms.ChoiceField(choices=ASSIGNABLE_ROLES)
    scope = forms.ChoiceField(label="Where", help_text="A whole group (chairman) or one institute (other roles).")

    def __init__(self, *args, groups, **kwargs):
        super().__init__(*args, **kwargs)
        self.groups = {g.pk: g for g in groups}
        institutes = Institute.objects.filter(group__in=groups, is_active=True).select_related("group")
        self.institutes = {i.pk: i for i in institutes}
        choices = []
        for group in groups:
            choices.append((f"g:{group.pk}", f"{group.name} — whole group"))
            for inst in (i for i in institutes if i.group_id == group.pk):
                choices.append((f"i:{inst.pk}", f"{group.name} — {inst.name}"))
        self.fields["scope"].choices = choices

    def clean_email(self):
        email = normalize_email(self.cleaned_data["email"])
        try:
            self.person = User.objects.get(email__iexact=email, is_active=True)
        except User.DoesNotExist:
            raise forms.ValidationError("No active user with this email. Create the login first.")
        return email

    def clean(self):
        cleaned = super().clean()
        role, scope = cleaned.get("role"), cleaned.get("scope")
        if not role or not scope or not hasattr(self, "person"):
            return cleaned

        kind, _, pk = scope.partition(":")
        group = institute = None
        if kind == "g":
            group = self.groups.get(int(pk))
        elif kind == "i":
            institute = self.institutes.get(int(pk))
            group = institute.group if institute else None
        if group is None:
            raise forms.ValidationError("Choose a valid group or institute.")

        needed = ROLE_SCOPE[Role(role)]
        if needed == Scope.GROUP and institute is not None:
            raise forms.ValidationError("A chairman is assigned to a whole group, not one institute.")
        if needed == Scope.INSTITUTE and institute is None:
            raise forms.ValidationError(f"A {Role(role).label} is assigned to one institute, not a whole group.")

        if Membership.objects.filter(
            user=self.person, role=role, group=group, institute=institute, ended_at__isnull=True
        ).exists():
            raise forms.ValidationError("This person already has this role there.")

        cleaned["group"], cleaned["institute"] = group, institute
        return cleaned
