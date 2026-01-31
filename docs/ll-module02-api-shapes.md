# LL Module 02 API Shapes — Clients, Matters, Notices

This document reflects the **exact response shapes and field names** from `app/http_api.py`.
All responses are scoped by org_id on the backend.

Base URL: `{{API_BASE_URL}}`
Auth header: `Authorization: Bearer <RAW_API_KEY>`

---

## GET /api/clients

**Behavior**
- No query params.
- Returns rows ordered by `created_at DESC`.
- Response wrapper: `{ data: [...], meta: { limit: 200 } }`.

**Example response**
```json
{
  "data": [
    {
      "id": "0a2b7c3d-5b8e-4b7c-9f6e-1f0d7a7b3c01",
      "org_id": "6a8e2b1d-2b46-4f49-8d6f-2f3e9a2a1d12",
      "name": "Acme Studios",
      "created_at": "2025-12-14T19:12:42.123456+00:00"
    }
  ],
  "meta": {
    "limit": 200
  }
}
```

**Fields**
- `id` (uuid)
- `org_id` (uuid)
- `name` (text, required)
- `created_at` (timestamptz)

---

## GET /api/matters?client_id=...

**Required query param**
- `client_id` (uuid)

**Behavior**
- Validates `client_id` is present and valid UUID.
- Returns rows ordered by `created_at DESC`.
- Response wrapper: `{ data: [...], meta: { limit: 200 } }`.

**Example response**
```json
{
  "data": [
    {
      "id": "b7e1b1f9-0f4a-4c59-b6e6-8cbe9c8c9f02",
      "client_id": "0a2b7c3d-5b8e-4b7c-9f6e-1f0d7a7b3c01",
      "title": "Brand Protection - 2025",
      "status": "open",
      "created_at": "2025-12-15T14:06:10.987654+00:00"
    }
  ],
  "meta": {
    "limit": 200
  }
}
```

**Fields**
- `id` (uuid)
- `client_id` (uuid)
- `title` (text, required)
- `status` (text, required; allowed values defined in DB)
- `created_at` (timestamptz)

---

## GET /api/notices?matter_id=...

**Required query param**
- `matter_id` (uuid)

**Behavior**
- Validates `matter_id` is present and valid UUID.
- Returns rows ordered by `created_at DESC`.
- Response wrapper: `{ data: [...], meta: { limit: 200 } }`.

**Example response**
```json
{
  "data": [
    {
      "id": "2e3a3bd0-8d5b-4f58-8d8a-1b7c3e7f0a04",
      "matter_id": "b7e1b1f9-0f4a-4c59-b6e6-8cbe9c8c9f02",
      "provider_id": "7c5d0a8f-9b0d-4d9c-9b2f-22a0f1a2b3c4",
      "status": "sent",
      "created_at": "2025-12-19T08:44:21.000000+00:00"
    }
  ],
  "meta": {
    "limit": 200
  }
}
```

**Fields**
- `id` (uuid)
- `matter_id` (uuid)
- `provider_id` (uuid, nullable)
- `status` (text)
- `created_at` (timestamptz)

---

## Error Responses

### 400 Missing query param
**/api/matters (missing client_id)**
```json
{
  "error": "client_id is required",
  "field": "client_id"
}
```

**/api/notices (missing matter_id)**
```json
{
  "error": "matter_id is required",
  "field": "matter_id"
}
```

### 400 Invalid UUID
**/api/matters (invalid client_id)**
```json
{
  "error": "client_id is invalid",
  "field": "client_id"
}
```

**/api/notices (invalid matter_id)**
```json
{
  "error": "matter_id is invalid",
  "field": "matter_id"
}
```

### 401/403 Auth errors
- Auth failures are raised via Flask `abort(...)` and may return HTML.
- Expect HTTP 401 for missing/invalid API key.
- Expect HTTP 403 for insufficient scope (if enabled).

### 404 Not found
- These list endpoints do **not** return 404; they return `200` with an empty `data` array when no records match.

### 500 Server error
- Unhandled errors return HTTP 500.
- Response body may be HTML if Flask handles the exception.

