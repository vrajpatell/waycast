import math

from rest_framework import serializers


class AnalyzeRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=200, trim_whitespace=True)
    destination = serializers.CharField(max_length=200, trim_whitespace=True)
    departure = serializers.DateTimeField(help_text="ISO-8601 with timezone, e.g. 2026-12-03T08:00:00Z")
    load_weight_lb = serializers.FloatField(min_value=0, max_value=120_000)
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    browser_weather = serializers.BooleanField(default=False)
    records = serializers.ListField(child=serializers.DictField(), max_length=2500, required=False)
    demo = serializers.BooleanField(default=False)
    hos_enabled = serializers.BooleanField(default=True)

    def validate_load_weight_lb(self, value):
        if not math.isfinite(value):
            raise serializers.ValidationError("Enter a finite weight.")
        return value

    def validate(self, attrs):
        if attrs["origin"].strip().lower() == attrs["destination"].strip().lower():
            raise serializers.ValidationError("Origin and destination must be different.")
        if attrs["demo"] and (attrs["origin"], attrs["destination"]) != ("Denver, CO", "Salt Lake City, UT"):
            raise serializers.ValidationError("The storm demo covers Denver, CO to Salt Lake City, UT.")
        return attrs
