export type RiskLevel = 1 | 2 | 3 | 4 | 5;
export type Interval = 10 | 25 | 50;
export type HeatMetric = "risk" | "wind" | "rain" | "snow";

export interface Weather {
  wind_mph: number;
  gust_mph: number | null;
  rain_in_hr: number;
  snow_in_hr: number;
  forecast_hour_iso: string;
}

export interface RiskAssessment {
  level: RiskLevel;
  label: string;
  factors: { wind: RiskLevel; rain: RiskLevel; snow: RiskLevel };
  drivers: string[];
  load_override: boolean;
  load_reason: string | null;
}

export interface Checkpoint {
  index: number;
  mile: number;
  lat: number;
  lon: number;
  drive_seconds: number;
  elapsed_seconds: number;
  eta_iso: string;
  segment_miles: number;
  weather: Weather;
  risk: RiskAssessment;
}

export interface RestStop {
  kind: "break" | "off_duty";
  mile: number;
  lat: number;
  lon: number;
  start_iso: string;
  end_iso: string;
  duration_seconds: number;
}

export interface RouteSummary {
  low_miles: number;
  moderate_miles: number;
  high_miles: number;
  severe_miles: number;
  no_travel_miles: number;
  avg_risk: number;
  max_risk: RiskLevel;
  max_risk_label: string;
  worst_checkpoint_index: number;
  distance_miles: number;
  checkpoint_count: number;
}

export interface Route {
  id: string;
  label: string;
  rank: number;
  recommended: boolean;
  provider: string;
  via_detour: boolean;
  distance_miles: number;
  drive_seconds: number;
  rest_seconds: number;
  trip_seconds: number;
  car_duration_seconds: number;
  departure_iso: string;
  arrival_iso: string;
  vertex_miles?: number[];
  geometry: { type: "LineString"; coordinates: [number, number][] };
  checkpoints: Checkpoint[];
  rest_stops: RestStop[];
  summary: RouteSummary;
}

export interface Recommendation {
  route_id: string | null;
  status: "clear" | "caution" | "no_travel";
  headline: string;
  reasons: string[];
  criteria: string[];
}

export interface Heatmap {
  start_iso: string;
  frames: number;
  cell: { lat_deg: number; lon_deg: number; miles: number };
  points: [number, number][];
  risk: (number | null)[][];
  wind_mph: (number | null)[][];
  rain_in_hr: (number | null)[][];
  snow_in_hr: (number | null)[][];
}

export interface Place {
  query: string;
  name: string;
  lat: number;
  lon: number;
}

export interface Analysis {
  departure_options: { delay_hours: number; departure_iso: string; route_id: string | null; summary: RouteSummary }[];
  rules: Rules;
  request: {
    demo: boolean;
    origin: string;
    destination: string;
    departure_iso: string;
    load_weight_lb: number;
    interval_miles: Interval;
    hos_enabled: boolean;
  };
  origin: Place;
  destination: Place;
  generated_at: string;
  routes: Route[];
  recommendation: Recommendation;
  heatmap: Heatmap;
  meta: {
    routing_provider: string;
    routes_found: number;
    routes_from_detours: number;
    truck_speed_cap_mph: number;
    forecast_points: number;
    timings_ms: Record<string, number>;
  };
}

export type Band = { threshold: number; level: RiskLevel; strict: boolean };
export type Rules = Record<"wind_mph" | "rain_in_hr" | "snow_in_hr", Band[]>;

export interface AnalyzeRequest {
  demo?: boolean;
  origin: string;
  destination: string;
  departure: string;
  load_weight_lb: number;
  interval_miles: Interval;
  hos_enabled: boolean;
}
