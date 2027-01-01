export interface TestResult {
  ok: boolean;
  stage: string;
  message: string;
  url?: string;
  scheme?: string;
  address?: string;
  port?: number | null;
  remark?: string;
  http_code?: number | null;
  time_total?: number | null;
  time_connect?: number | null;
  time_tls?: number | null;
  time_appconnect?: number | null;
  size_download?: number | null;
  speed_download?: number | null;
  exit_ip?: string;
  exit_country?: string;
  log?: string[];
}

export interface BulkRow extends TestResult {
  uri: string;
}

export interface TestRequest {
  uri: string;
  url: string;
  timeout: number;
  exit_ip: boolean;
}

export interface BulkRequest {
  text: string;
  url: string;
  timeout: number;
  workers: number;
  exit_ip: boolean;
  stream: true;
}

export type BulkEvent =
  | { type: "start"; total: number; skipped: number }
  | {
      type: "result";
      index: number;
      result: BulkRow;
      done: number;
      total: number;
      working: number;
    }
  | { type: "done"; ok: true; total: number; working: number; skipped: number }
  | { type: "error"; message: string };

export interface ErrorResponse {
  ok: false;
  stage?: string;
  message?: string;
  log?: string[];
}

export interface SubscriptionResponse {
  ok: boolean;
  uris?: string[];
  message?: string;
}

export interface HealthResponse {
  ok: boolean;
  xray: boolean;
}

export interface TestOptions {
  url: string;
  timeout: number;
  workers: number;
  exit_ip: boolean;
}

export interface FormState {
  subscription: string;
  uri: string;
  url: string;
  timeout: number;
  workers: number;
  exitIp: boolean;
}
