# LL Module 02 WeWeb Page Checklists — Clients → Matters → Notices

Each checklist item must be satisfied before the page is considered done.

---

## /clients — Clients List

- GET `/api/clients` runs on load
- Client-side search filters by `name`
- Table renders `name`, `created_at`, `id`
- If `name` is empty, show `(unnamed)` + `id`
- Row click navigates to `/clients/:clientId`
- Loading/empty/error slots are present
- 401/403 redirects to `/settings`
- 404 shows “Not found or not authorized”
- Authorization-only header is used on requests
- No cross-context navigation (row id only from current list)

---

## /clients/:clientId — Client + Matters

- GET `/api/matters?client_id=:clientId` runs on load
- Header shows client context (name or `clientId` fallback)
- Matters table renders `title`, `status`, `created_at`, `id`
- If `title` is empty, show `(untitled)` + `id`
- Row click navigates to `/clients/:clientId/matters/:matterId`
- Loading/empty/error slots are present
- 401/403 redirects to `/settings`
- 404 shows “Not found or not authorized”
- Authorization-only header is used on requests
- No cross-context navigation (uses current route clientId)

---

## /clients/:clientId/matters/:matterId — Matter + Notices

- GET `/api/notices?matter_id=:matterId` runs on load
- Breadcrumbs show Clients → Client → Matter
- Matter display shows `title` or `matterId` fallback
- Notices table renders `provider_id`, `status`, `created_at`, `id`
- If `provider_id` is empty, show `(unknown provider)` + `id`
- If `status` is missing, hide status badge
- Row click opens DetailDrawer (if no detail endpoint) OR routes to `/notices/:noticeId` (if available)
- DetailDrawer binds to selected notice JSON
- “Create notice” CTA is disabled with tooltip (POST not supported)
- Loading/empty/error slots are present
- 401/403 redirects to `/settings`
- 404 shows “Not found or not authorized”
- Authorization-only header is used on requests
- No cross-context navigation (uses current route matterId)

