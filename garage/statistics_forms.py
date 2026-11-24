from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .forms import LocalDateTimeField
from .maintenance_forms import DecimalInput, SpanishWebMixin
from .models import Bike, Category, Item
from .ordering import by_name
from .services.ownership import get_inventory, require_actor, scoped_inventory
from .web_forms import LOCAL_WIDGET, ZONE_HELP, clean_zone, convert_local_fields


class StatisticsForm(SpanishWebMixin, forms.Form):
    # Empty is «no filter» here, so it says so (garage-047 F09).
    bike = forms.ModelChoiceField(Bike.objects.none(), required=False, label="Bici (uso observado)", empty_label="Todas")
    category = forms.ModelChoiceField(Category.objects.none(), required=False, label="Categoría", empty_label="Todas")
    item = forms.ModelChoiceField(Item.objects.none(), required=False, label="Objeto", empty_label="Todos")
    started_from = LocalDateTimeField(required=False, widget=LOCAL_WIDGET, label="Desde (incluido)")
    started_to = LocalDateTimeField(required=False, widget=LOCAL_WIDGET, label="Hasta (excluido; vacío: ahora)")
    time_zone = forms.CharField(initial="UTC", help_text=ZONE_HELP, label="Zona IANA")

    def __init__(self, *args, user, **kwargs):
        self.actor = require_actor(user)
        super().__init__(*args, **kwargs)
        for name, model in (("bike", Bike), ("category", Category), ("item", Item)):
            self.fields[name].queryset = by_name(scoped_inventory(self.actor, model))
            # Resolve submitted UUIDs first: unowned/malformed identifiers are 404.
            if self.is_bound and self.data.get(name):
                get_inventory(self.actor, model, self.data[name])

    def clean_time_zone(self):
        return clean_zone(self.cleaned_data["time_zone"])

    def clean(self):
        cleaned = convert_local_fields(self, super().clean(), ("started_from", "started_to"))
        start, end = cleaned.get("started_from"), cleaned.get("started_to")
        if start is not None and end is not None and start >= end:
            self.add_error("started_to", "El final debe seguir al inicio.")
        return cleaned


GOAL_ERROR = "Escribe los km de una semana, de 1 a 2.000, con un decimal como mucho."
GOAL_HELP = ("De lunes a domingo, con todas tus salidas. Vale desde esta semana; las anteriores conservan el objetivo que tenían. "
             "El primero vale también para las semanas anteriores.")


class GoalKmInput(DecimalInput):
    """The app's decimal field, with one message for the range and the decimals: «0,25» breaks both and says it once."""

    def run_validators(self, value):
        try:
            super().run_validators(value)
        except ValidationError:
            raise ValidationError(GOAL_ERROR, code="goal_range") from None


class WeeklyGoalForm(SpanishWebMixin, forms.Form):
    """Km of a week (garage-051 D21, §6.5): from 1 to 2.000, one decimal at most; the view turns them into metres."""
    km = GoalKmInput(label="Km por semana", min_value=Decimal(1), max_value=Decimal(2000), decimal_places=1, help_text=GOAL_HELP)
