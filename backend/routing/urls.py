from django.urls import path

from .views import AnalyzeView, HealthView, RulesView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("rules/", RulesView.as_view(), name="rules"),
    path("analyze/", AnalyzeView.as_view(), name="analyze"),
]
