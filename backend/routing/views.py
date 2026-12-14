import hashlib
import json
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import FileResponse, Http404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.views import exception_handler as drf_exception_handler

from .domain.risk import rules_payload
from .providers.http import UpstreamError
from .serializers import AnalyzeRequestSerializer
from .services.analysis import AnalysisError, analyze_trip

log = logging.getLogger(__name__)


def exception_handler(exc, context):
    """Every error response has the shape {"error": str, "details"?: {...}}."""
    response = drf_exception_handler(exc, context)
    if response is not None:
        data = response.data
        if isinstance(data, dict) and "detail" in data and len(data) == 1:
            response.data = {"error": str(data["detail"])}
        else:
            first = _first_message(data)
            response.data = {"error": first or "Invalid request.", "details": data}
    return response


def _first_message(data):
    if isinstance(data, dict):
        for key, val in data.items():
            msg = _first_message(val)
            if msg:
                return msg if key == "non_field_errors" else f"{key.replace('_', ' ').capitalize()}: {msg}"
    if isinstance(data, list) and data:
        return _first_message(data[0])
    if isinstance(data, str):
        return data
    return None


class HealthView(APIView):
    throttle_classes = []

    def get(self, request):
        return Response({"status": "ok"})


class RulesView(APIView):
    throttle_classes = []

    def get(self, request):
        return Response(rules_payload())


class AnalyzeView(APIView):
    """
    POST /api/analyze/
    {origin, destination, departure, load_weight_lb, interval_miles, hos_enabled}
    -> 3 ranked routes with ETA-aligned checkpoints, a recommendation, and a 0-48 h heatmap.
    """

    def post(self, request):
        ser = AnalyzeRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        p = ser.validated_data

        key_src = json.dumps(
            {
                "o": p["origin"].lower(),
                "d": p["destination"].lower(),
                "t": p["departure"].isoformat(),
                "w": p["load_weight_lb"],
                "i": p["interval_miles"],
                "h": p["hos_enabled"],
                "demo": p["demo"],
            },
            sort_keys=True,
        )
        key = "analysis:v4:" + hashlib.sha256(key_src.encode()).hexdigest()
        cached = None if p["browser_weather"] else cache.get(key)
        if cached is not None:
            return Response(cached)

        try:
            result = analyze_trip(
                origin=p["origin"],
                destination=p["destination"],
                departure=p["departure"],
                load_weight_lb=p["load_weight_lb"],
                interval_miles=p["interval_miles"],
                hos_enabled=p["hos_enabled"],
                demo=p["demo"],
                browser_weather=p["browser_weather"],
                records=p.get("records"),
            )
        except AnalysisError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except UpstreamError as exc:
            log.warning("Upstream failure: %s", exc)
            code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.status == 429 else status.HTTP_502_BAD_GATEWAY
            return Response({"error": f"{exc.service} {exc.message}.", "service": exc.service}, status=code)

        if not p["browser_weather"]:
            cache.set(key, result, settings.ANALYSIS_CACHE_SECONDS)
        return Response(result)


def spa_index(request, path=""):
    """Serve the built React app for any non-API path (production single-service deploy)."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend build not found. Run the Vite dev server or build the frontend.")
    return FileResponse(open(index, "rb"), content_type="text/html")
