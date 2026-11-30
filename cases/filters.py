import re
from collections import defaultdict

import django_filters
from django import forms
from django.db.models import Q
from phonenumber_field.phonenumber import to_python

from accounts.models import User
from cobrands.registry import get_cobrand

from .forms import FilterForm
from .models import Action, Case, Complaint
from .widgets import SearchWidget


def get_wards():
    cobrand = get_cobrand()
    wards = {ward.gss_code: ward.name for ward in cobrand.wards}
    wards["outside"] = f"Outside {cobrand.body_name}"
    groups = {w.group for w in cobrand.wards}
    for group in groups:
        wards[group] = group
    return wards


class CaseFilter(django_filters.FilterSet):
    search = django_filters.CharFilter(
        label="", method="search_filter", widget=SearchWidget
    )
    assigned = django_filters.ChoiceFilter(
        choices=[
            ("me", "Assigned to me"),
            ("others", "Assigned to others"),
            ("none", "Unassigned"),
        ],
        method="assigned_filter",
    )
    uprn = django_filters.CharFilter()
    ward = django_filters.MultipleChoiceFilter(
        choices=[],
        label="Case location",
        widget=forms.CheckboxSelectMultiple,
        method="ward_filter",
    )
    created = django_filters.DateRangeFilter(label="Created")
    modified = django_filters.DateRangeFilter(label="Last updated")
    closed = django_filters.ChoiceFilter(
        label="Closed cases",
        # Don't display an option for an empty selection.
        empty_label=None,
        choices=[
            ("none", "Not included"),
            ("include", "Included"),
            ("only", "Only"),
        ],
        method="closed_filter",
        initial="none",
    )
    complaints = django_filters.ChoiceFilter(
        label="Complaints",
        choices=[
            ("highest", "Highest to lowest"),
            ("lowest", "Lowest to highest"),
        ],
        method="complaints_filter",
    )
    priority_only = django_filters.Filter(
        label="Priority only", widget=forms.CheckboxInput, method="priority_only_filter"
    )
    last_update_was_complaint = django_filters.Filter(
        label="Only show cases where the last update was a complaint",
        widget=forms.CheckboxInput,
        method="last_update_was_complaint_filter",
    )
    followed_by_me = django_filters.Filter(
        label="Only show cases I follow",
        widget=forms.CheckboxInput,
        method="followed_by_me_filter",
    )

    class Meta:
        model = Case
        form = FilterForm
        fields = ["kind", "where", "estate"]

    def __init__(self, data, *args, **kwargs):

        # Allows using initial values as defaults for filters.
        # See https://django-filter.readthedocs.io/en/stable/guide/tips.html#using-initial-values-as-defaults
        if data is not None:
            data = data.copy()
            for name, f in self.base_filters.items():
                initial = f.extra.get("initial")
                if not data.get(name) and initial:
                    data[name] = initial

        user = kwargs["request"].user
        super().__init__(data, *args, **kwargs)

        self.filters.move_to_end("search", last=False)
        self.filters["kind"].label = "Noise type"
        self.filters["where"].label = "Noise location type"
        self.filters["estate"].label = f"{get_cobrand().body_name} Estates property?"
        self.filters["ward"].extra["choices"] = list(get_wards().items())

        assignees = (
            Case.objects.filter(assigned__isnull=False)
            .values("assigned__first_name", "assigned__last_name", "assigned")
            .distinct()
            .order_by("assigned__first_name", "assigned__last_name")
        )
        ids = set()
        for assignee in assignees:
            id = assignee["assigned"]
            name = (
                f"{assignee['assigned__first_name']} {assignee['assigned__last_name']}"
            )
            self.filters["assigned"].extra["choices"].append((id, name))
            ids.add(id)
        try:
            user = User.objects.get(id=data.get("assigned", ""))
            if user.id not in ids:
                self.filters["assigned"].extra["choices"].append((user.id, user))
        except (User.DoesNotExist, ValueError):
            pass
        uprn = data.get("uprn")
        if not uprn:
            self.filters["uprn"].extra["widget"] = forms.HiddenInput

    def priority_only_filter(self, queryset, name, value):
        if value:
            return queryset.filter(priority=True)
        return queryset

    def closed_filter(self, queryset, name, value):
        if value == "none":
            return queryset.exclude_closed_or_merged_into_closed()
        elif value == "include":
            return queryset
        elif value == "only":
            return queryset.closed_or_merged_into_closed()
        return queryset  # pragma: no cover - should not be reachable.

    def complaints_filter(self, queryset, name, value):
        qs = queryset.annotate_total_complaints()
        if value == "highest":
            return qs.order_by("-total_complaints")
        elif value == "lowest":
            return qs.order_by("total_complaints")
        return qs  # pragma: no cover - should not be reachable.

    def last_update_was_complaint_filter(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(last_update_type=Case.LastUpdateTypes.COMPLAINT)

    def followed_by_me_filter(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(followers=self.request.user)

    def assigned_filter(self, queryset, name, value):
        if value == "me":
            return queryset.filter(assigned=self.request.user)
        elif value == "others":
            return queryset.exclude(assigned=self.request.user).exclude(assigned=None)
        elif value == "none":
            return queryset.filter(assigned=None)
        else:
            return queryset.filter(assigned=value)

    def ward_filter(self, queryset, name, value):
        wards_by_group = defaultdict(list)
        for w in get_cobrand().wards:
            wards_by_group[w.group].append(w.gss_code)
        for i, v in list(enumerate(value)):
            if wards := wards_by_group[v]:
                # Replace the ward name value with the corresponding list of wards.
                value[i : i + 1] = wards
        return queryset.filter(ward__in=value)

    def search_filter(self, queryset, name, value):
        # postcode_lookup = cobrand.api.addresses_for_postcode(value)
        # addresses = postcode_lookup.get("addresses", [])
        # street_lookup = cobrand.api.addresses_for_string(value)
        # addresses.extend(street_lookup.get("addresses", []))
        # addresses = list(map(lambda x: x["value"], addresses))
        # roads = cobrand.api.matching_roads(value)
        # URPN cases in any of the addresses found by postcode/street lookup above
        # uprn_search = Q(uprn__in=addresses)

        # If the search term is a phone number, canonicalise it for search
        phone_parsed = to_python(value)
        if phone_parsed and phone_parsed.is_valid():
            value = str(phone_parsed)

        # Each related table is searched in its own query and the case IDs
        # from these are taken unioned into a single set which we then query
        # cases against, alongside other case-level fields.
        # Including all the relations in one filter call would make Django
        # LEFT JOIN them all at once, giving a row for every complaint x
        # perpetrator x action combo...

        # People with matching name/address/contact details
        people = (
            Q(first_name__icontains=value)
            | Q(last_name__icontains=value)
            | Q(address__icontains=value)
            | Q(email__icontains=value)
            | Q(phone__icontains=value)
        )
        if " " in value:
            first, last = value.split(maxsplit=1)
            people |= Q(first_name__icontains=first) & Q(last_name__icontains=last)
        matching_people = User.objects.filter(people).values("id")

        # Complaints with a matching complainant or matching descriptions/details
        complaint_case_ids = Complaint.objects.filter(
            Q(complainant__in=matching_people)
            | Q(rooms__icontains=value)
            | Q(description__icontains=value)
            | Q(effect__icontains=value)
        ).values("case_id")

        # Cases with a matching perpetrator
        perpetrator_case_ids = Case.perpetrators.through.objects.filter(
            user__in=matching_people
        ).values("case_id")

        # Actions with matching notes
        action_case_ids = Action.objects.filter(notes__icontains=value).values(
            "case_id"
        )

        related_case_ids = complaint_case_ids.union(
            perpetrator_case_ids, action_case_ids
        )

        # Cases with matching UPRN, location or other kind, or ID
        queries = (
            Q(pk__in=related_case_ids)
            | Q(location_cache__icontains=value)
            | Q(uprn=value)
            | Q(kind_other__icontains=value)
        )
        if re.match("[0-9]+$", value):
            queries |= Q(pk=value)

        return queryset.filter(queries)
