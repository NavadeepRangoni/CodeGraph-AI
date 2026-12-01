/** Mirrors HealthResponse in backend/app/api/health.py. */
export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  python_version: string;
  timestamp: string;
}
