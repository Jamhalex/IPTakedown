# LL Module 02 WeWeb Bindings — Clients → Matters → Notices

This document lists the binding names, request definitions, and refresh rules used in Module 02.

## Secure Storage Keys (reuse Module 01)
- `apiKey` (string, required)
- `apiBaseUrl` (string, optional override)

## Global Variables (reuse Module 01)
- `apiBaseUrl` = `secure.apiBaseUrl || Env.API_BASE_URL`
- `apiKey` = `secure.apiKey`

## Route Params + Local State
- `route.params.clientId`
- `route.params.matterId`
- `route.params.noticeId` (optional)

Local state:
- `searchText` (clients list filter)
- `selectedNotice` (object; set on notice row click for DetailDrawer)

## Requests (Collections)

All requests must include headers:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

### clientsList
- GET `{{apiBaseUrl}}/api/clients`
- UI uses: `data[]` (id, org_id, name, created_at)

### mattersList
- GET `{{apiBaseUrl}}/api/matters?client_id={{route.params.clientId}}`
- UI uses: `data[]` (id, client_id, title, status, created_at)

### noticesList
- GET `{{apiBaseUrl}}/api/notices?matter_id={{route.params.matterId}}`
- UI uses: `data[]` (id, matter_id, provider_id, status, created_at)

## Derived Display Fields (recommended)

- `clientDisplayName` = `name || "(unnamed)"`
- `matterDisplayName` = `title || "(untitled)"`
- `noticeDisplayProvider` = `provider_id || "(unknown provider)"`

## Derived / Filtered Lists

### filteredClients
- Source: `clientsList.data`
- Filter: name contains `searchText` (case-insensitive)
- Use for `/clients` table binding

## Refresh Rules

- On `/clients` load → run `clientsList`
- On `/clients/:clientId` load → run `mattersList`
- On `/clients/:clientId/matters/:matterId` load → run `noticesList`
- On any 401/403 → redirect `/settings`

## Error Routing Rules

- 401/403 → redirect `/settings` + show “Not authorized”
- 404 → “Not found or not authorized”
- 500/network → show retry banner

